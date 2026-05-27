from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from typing import Any

import customtkinter as ctk
import httpx
from tkinter import messagebox

BASE_URL = "http://localhost:8000"
POLL_MS = 120
GLOBAL_RECIPIENT = "global"


class SecureMessengerGUI:
    """Modern desktop chat client for the Secure Messenger backend."""

    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title("Secure Messaging")
        self.root.geometry("400x650")
        self.root.minsize(380, 620)

        self.token: str | None = None
        self.username: str | None = None

        self._http = httpx.Client(timeout=12.0)
        self._stream_stop = threading.Event()
        self._stream_thread: threading.Thread | None = None
        self._ui_events: queue.Queue[dict[str, Any]] = queue.Queue()

        self.container = ctk.CTkFrame(self.root, fg_color="transparent")
        self.container.pack(fill="both", expand=True, padx=12, pady=12)

        self._build_auth_screen()
        self.root.after(POLL_MS, self._drain_ui_events)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- Auth ----------

    def _build_auth_screen(self) -> None:
        self._clear_container()

        card = ctk.CTkFrame(self.container, corner_radius=18)
        card.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.95, relheight=0.9)

        ctk.CTkLabel(card, text="🔐", font=ctk.CTkFont(size=44)).pack(pady=(20, 6))
        ctk.CTkLabel(card, text="Secure Messaging", font=ctk.CTkFont(size=24, weight="bold")).pack()
        ctk.CTkLabel(card, text="Private chat, real-time delivery", text_color="gray70").pack(pady=(4, 16))

        self.auth_mode = ctk.StringVar(value="Login")
        self.mode_selector = ctk.CTkSegmentedButton(
            card,
            values=["Login", "Register"],
            variable=self.auth_mode,
            command=self._on_auth_mode_change,
        )
        self.mode_selector.pack(fill="x", padx=24, pady=(4, 14))

        self.auth_user = ctk.StringVar()
        self.auth_pass = ctk.StringVar()
        self.show_password = False

        self.user_entry = ctk.CTkEntry(
            card,
            textvariable=self.auth_user,
            placeholder_text="Username",
            justify="right",
            height=42,
        )
        self.user_entry.pack(fill="x", padx=24, pady=(6, 10))

        pass_row = ctk.CTkFrame(card, fg_color="transparent")
        pass_row.pack(fill="x", padx=24)
        pass_row.grid_columnconfigure(0, weight=1)

        self.pass_entry = ctk.CTkEntry(
            pass_row,
            textvariable=self.auth_pass,
            placeholder_text="Password",
            show="*",
            justify="right",
            height=42,
        )
        self.pass_entry.grid(row=0, column=0, sticky="ew")

        self.toggle_pass_btn = ctk.CTkButton(
            pass_row,
            width=60,
            text="Show",
            command=self._toggle_password,
        )
        self.toggle_pass_btn.grid(row=0, column=1, padx=(8, 0))

        self.auth_status = ctk.StringVar(value="")
        ctk.CTkLabel(card, textvariable=self.auth_status, text_color="#ef4444", wraplength=300).pack(pady=(10, 0))

        self.auth_action_btn = ctk.CTkButton(card, text="Login", height=44, command=self._start_auth)
        self.auth_action_btn.pack(fill="x", padx=24, pady=(18, 12))

        self.pass_entry.bind("<Return>", lambda _e: self._start_auth())
        self.user_entry.focus_set()

    def _on_auth_mode_change(self, mode: str) -> None:
        self.auth_action_btn.configure(text=mode)
        self.auth_status.set("")

    def _toggle_password(self) -> None:
        self.show_password = not self.show_password
        self.pass_entry.configure(show="" if self.show_password else "*")
        self.toggle_pass_btn.configure(text="Hide" if self.show_password else "Show")

    def _set_auth_loading(self, loading: bool) -> None:
        if loading:
            self.auth_action_btn.configure(state="disabled", text="Working...")
            self.mode_selector.configure(state="disabled")
        else:
            self.auth_action_btn.configure(state="normal", text=self.auth_mode.get())
            self.mode_selector.configure(state="normal")

    def _start_auth(self) -> None:
        username = self.auth_user.get().strip()
        password = self.auth_pass.get().strip()
        mode = self.auth_mode.get().lower()

        if not username or not password:
            self.auth_status.set("Username and password are required.")
            return

        self.auth_status.set("")
        self._set_auth_loading(True)
        threading.Thread(target=self._auth_worker, args=(mode, username, password), daemon=True).start()

    def _auth_worker(self, mode: str, username: str, password: str) -> None:
        try:
            if mode == "register":
                r = self._http.post(f"{BASE_URL}/register", json={"username": username, "password": password})
                if not r.is_success and r.status_code != 400:
                    self._ui_events.put({"type": "auth_error", "message": f"Registration failed ({r.status_code})."})
                    return

            login = self._http.post(f"{BASE_URL}/login", json={"username": username, "password": password})
            if not login.is_success:
                detail = self._extract_detail(login)
                self._ui_events.put({"type": "auth_error", "message": f"Login failed: {detail}"})
                return

            token = login.json().get("access_token")
            if not token:
                self._ui_events.put({"type": "auth_error", "message": "Server did not return a token."})
                return

            self._ui_events.put({"type": "auth_ok", "token": token, "username": username})
        except httpx.RequestError as exc:
            self._ui_events.put({"type": "auth_error", "message": f"Network error: {exc}"})

    # ---------- Chat ----------

    def _build_chat_screen(self) -> None:
        self._clear_container()

        shell = ctk.CTkFrame(self.container, corner_radius=16)
        shell.pack(fill="both", expand=True)

        header = ctk.CTkFrame(shell, corner_radius=0, height=74)
        header.pack(fill="x", padx=10, pady=(10, 8))
        header.grid_columnconfigure(0, weight=1)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.grid(row=0, column=0, sticky="w", padx=12, pady=10)

        ctk.CTkLabel(title_col, text="Secure Messaging", font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(title_col, text=f"Hello, {self.username}", text_color="gray75").pack(anchor="w")
        ctk.CTkLabel(title_col, text="Global Chatroom / חדר קבוצתי כללי", text_color="gray70").pack(anchor="w")

        status_col = ctk.CTkFrame(header, fg_color="transparent")
        status_col.grid(row=0, column=1, padx=(0, 8))
        ctk.CTkLabel(status_col, text="●", text_color="#22c55e", font=ctk.CTkFont(size=16)).pack(side="left", padx=(0, 4))
        self.connection_label = ctk.CTkLabel(status_col, text="Connected / מחובר", text_color="#86efac")
        self.connection_label.pack(side="left")

        logout_btn = ctk.CTkButton(header, width=72, text="Logout", fg_color="#dc2626", hover_color="#b91c1c", command=self._logout)
        logout_btn.grid(row=0, column=2, padx=(6, 12), pady=10)

        self.chat_scroll = ctk.CTkScrollableFrame(shell, corner_radius=12)
        self.chat_scroll.pack(fill="both", expand=True, padx=12, pady=(2, 8))
        self.chat_scroll.grid_columnconfigure(0, weight=1)

        composer = ctk.CTkFrame(shell, corner_radius=12)
        composer.pack(fill="x", padx=12, pady=(0, 12))
        composer.grid_columnconfigure(0, weight=1)

        self.message_var = ctk.StringVar()
        self.message_entry = ctk.CTkEntry(
            composer,
            textvariable=self.message_var,
            placeholder_text="הקלד הודעה לקבוצה...",
            justify="right",
            height=42,
        )
        self.message_entry.grid(row=0, column=0, sticky="ew", padx=(10, 8), pady=10)
        self.message_entry.bind("<Return>", self._send_message_event)

        self.send_btn = ctk.CTkButton(composer, text="Send", width=92, height=42, command=self._send_message)
        self.send_btn.grid(row=0, column=1, padx=(0, 10), pady=10)

        self._append_system("Loading history...")
        threading.Thread(target=self._load_history_worker, daemon=True).start()
        self._start_stream_listener()
        self.message_entry.focus_set()

    def _append_bubble(self, sender: str, content: str, ts: str, outgoing: bool) -> None:
        row = ctk.CTkFrame(self.chat_scroll, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=4)

        bubble_color = "#2563eb" if outgoing else "#334155"
        text_color = "#f8fafc" if outgoing else "#e2e8f0"
        name_color = "#bfdbfe" if outgoing else "#93c5fd"
        align = "e" if outgoing else "w"
        side = "right" if outgoing else "left"

        bubble = ctk.CTkFrame(row, fg_color=bubble_color, corner_radius=14)
        bubble.pack(side=side, padx=8, anchor=align)

        ctk.CTkLabel(bubble, text=sender, text_color=name_color, font=ctk.CTkFont(size=12, weight="bold"), anchor="e", justify="right").pack(
            anchor="e", padx=10, pady=(8, 1)
        )
        ctk.CTkLabel(
            bubble,
            text=content,
            text_color=text_color,
            wraplength=240,
            justify="right",
            anchor="e",
            font=ctk.CTkFont(size=14),
        ).pack(anchor="e", padx=10, pady=(0, 2))
        ctk.CTkLabel(bubble, text=ts, text_color="#cbd5e1", font=ctk.CTkFont(size=10)).pack(anchor="e", padx=10, pady=(0, 6))

        self.root.after(10, self._scroll_to_bottom)

    def _append_system(self, text: str) -> None:
        row = ctk.CTkFrame(self.chat_scroll, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=2)
        ctk.CTkLabel(row, text=text, text_color="gray65", font=ctk.CTkFont(size=11)).pack()
        self.root.after(10, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        try:
            self.chat_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    # ---------- Networking ----------

    def _load_history_worker(self) -> None:
        if not self.token:
            return
        try:
            r = self._http.get(f"{BASE_URL}/messages", headers=self._auth_headers())
            if not r.is_success:
                self._ui_events.put({"type": "system", "text": f"Failed to load history ({r.status_code})."})
                return
            for msg in r.json():
                sender = msg.get("sender", "?")
                content = msg.get("content", "")
                ts = self._fmt_ts(msg.get("created_at"))
                self._ui_events.put(
                    {
                        "type": "message",
                        "sender": sender,
                        "content": content,
                        "timestamp": ts,
                        "outgoing": sender == self.username,
                    }
                )
            self._ui_events.put({"type": "system", "text": "History loaded."})
        except httpx.RequestError as exc:
            self._ui_events.put({"type": "system", "text": f"History error: {exc}"})

    def _start_stream_listener(self) -> None:
        self._stream_stop.clear()
        self._stream_thread = threading.Thread(target=self._stream_worker, daemon=True)
        self._stream_thread.start()

    def _stream_worker(self) -> None:
        if not self.token:
            return

        while not self._stream_stop.is_set():
            try:
                with httpx.Client(timeout=None) as stream_client:
                    with stream_client.stream("GET", f"{BASE_URL}/stream", headers=self._auth_headers()) as response:
                        if response.status_code != 200:
                            self._ui_events.put({"type": "status", "connected": False})
                            self._ui_events.put({"type": "system", "text": f"Stream rejected ({response.status_code}), retrying..."})
                            time.sleep(2)
                            continue

                        self._ui_events.put({"type": "status", "connected": True})
                        for line in response.iter_lines():
                            if self._stream_stop.is_set():
                                return
                            if not line:
                                continue

                            txt = line.decode("utf-8") if isinstance(line, bytes) else line
                            if not txt.startswith("data:"):
                                continue

                            payload = txt[5:].strip()
                            if not payload:
                                continue

                            try:
                                message = json.loads(payload)
                            except json.JSONDecodeError:
                                continue

                            sender = message.get("sender")
                            if not sender:
                                continue
                            if sender == self.username:
                                continue

                            self._ui_events.put(
                                {
                                    "type": "message",
                                    "sender": sender,
                                    "content": message.get("content", ""),
                                    "timestamp": self._fmt_ts(message.get("created_at")),
                                    "outgoing": False,
                                }
                            )
            except httpx.RequestError as exc:
                if self._stream_stop.is_set():
                    return
                self._ui_events.put({"type": "status", "connected": False})
                self._ui_events.put({"type": "system", "text": f"Disconnected: {exc}. Reconnecting..."})
                time.sleep(2)
            except Exception as exc:
                if self._stream_stop.is_set():
                    return
                self._ui_events.put({"type": "status", "connected": False})
                self._ui_events.put({"type": "system", "text": f"Stream error: {exc}. Reconnecting..."})
                time.sleep(2)

    def _send_message_event(self, _event: Any) -> None:
        self._send_message()

    def _send_message(self) -> None:
        if not self.token or not self.username:
            return

        content = self.message_var.get().strip()

        if not content:
            return

        self.send_btn.configure(state="disabled", text="Sending...")
        threading.Thread(target=self._send_worker, args=(content,), daemon=True).start()

    def _send_worker(self, content: str) -> None:
        try:
            r = self._http.post(
                f"{BASE_URL}/messages",
                headers=self._auth_headers(),
                json={"recipient": GLOBAL_RECIPIENT, "content": content},
            )
            if not r.is_success:
                self._ui_events.put({"type": "send_fail", "text": self._extract_detail(r)})
                return

            ts = self._fmt_ts(r.json().get("created_at"))
            self._ui_events.put(
                {
                    "type": "send_ok",
                    "sender": self.username,
                    "content": content,
                    "timestamp": ts,
                }
            )
        except httpx.RequestError as exc:
            self._ui_events.put({"type": "send_fail", "text": str(exc)})

    # ---------- Event loop / state ----------

    def _drain_ui_events(self) -> None:
        while True:
            try:
                ev = self._ui_events.get_nowait()
            except queue.Empty:
                break

            et = ev.get("type")
            if et == "auth_error":
                self.auth_status.set(ev.get("message", "Authentication failed."))
                self._set_auth_loading(False)
            elif et == "auth_ok":
                self.token = ev["token"]
                self.username = ev["username"]
                self._set_auth_loading(False)
                self._build_chat_screen()
            elif et == "message":
                self._append_bubble(ev.get("sender", "?"), ev.get("content", ""), ev.get("timestamp", ""), bool(ev.get("outgoing")))
            elif et == "system":
                self._append_system(ev.get("text", ""))
            elif et == "status":
                connected = bool(ev.get("connected"))
                if hasattr(self, "connection_label"):
                    self.connection_label.configure(
                        text="Connected / מחובר" if connected else "Reconnecting / מתחבר...",
                        text_color="#86efac" if connected else "#fca5a5",
                    )
            elif et == "send_ok":
                self.send_btn.configure(state="normal", text="Send")
                self.message_var.set("")
                self._append_bubble(ev.get("sender", "me"), ev.get("content", ""), ev.get("timestamp", ""), True)
            elif et == "send_fail":
                self.send_btn.configure(state="normal", text="Send")
                messagebox.showerror("Send Failed", f"Could not send message: {ev.get('text', '')}")

        self.root.after(POLL_MS, self._drain_ui_events)

    def _logout(self) -> None:
        self._stream_stop.set()
        self.token = None
        self.username = None
        self._build_auth_screen()

    def _on_close(self) -> None:
        self._stream_stop.set()
        try:
            self._http.close()
        except Exception:
            pass
        self.root.destroy()

    # ---------- Helpers ----------

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @staticmethod
    def _extract_detail(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(data.get("detail", f"HTTP {resp.status_code}"))
            return f"HTTP {resp.status_code}"
        except Exception:
            return resp.text or f"HTTP {resp.status_code}"

    @staticmethod
    def _fmt_ts(raw: Any) -> str:
        if not raw:
            return datetime.now().strftime("%H:%M")
        if isinstance(raw, str):
            try:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return parsed.strftime("%H:%M")
            except ValueError:
                return datetime.now().strftime("%H:%M")
        return datetime.now().strftime("%H:%M")

    def _clear_container(self) -> None:
        for widget in self.container.winfo_children():
            widget.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    app = SecureMessengerGUI()
    app.run()


if __name__ == "__main__":
    main()
