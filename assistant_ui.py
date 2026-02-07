import customtkinter as ctk
import threading
import sys
import traceback

# Try to import logic and voice_listener with robust error handling
try:
    from logic import AssistantLogic
    from voice_listener import VoiceListener
except ImportError as e:
    print(f"CRITICAL ERROR: {e}")
    print("Ensure logic.py and voice_listener.py are in the directory.")
    sys.exit(1)

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")


class AssistantUI(ctk.CTk):
    def __init__(self):
        super().__init__()

        # State flags
        self.is_running = True
        self.voice_active = False
        self.logic = None
        self.voice_listener = None

        # Window setup
        self.title("Smart Assistant v2.0 (Hardened)")
        self.geometry("750x600")
        self.minsize(600, 400)

        # Grid configuration
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # 1. Console Area
        self.console = ctk.CTkTextbox(
            self,
            height=400,
            state="disabled",
            font=("Consolas", 12),
            wrap="word",
            activate_scrollbars=True,
        )
        self.console.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="nsew")

        # 2. Input Frame
        self.input_frame = ctk.CTkFrame(self)
        self.input_frame.grid(row=1, column=0, padx=20, pady=(0, 20), sticky="ew")
        self.input_frame.grid_columnconfigure(0, weight=1)

        # 3. Text Input
        self.input_field = ctk.CTkEntry(
            self.input_frame,
            placeholder_text="Type command here...",
            height=40,
            font=("Arial", 13),
        )
        self.input_field.grid(row=0, column=0, padx=(10, 5), pady=10, sticky="ew")
        self.input_field.bind("<Return>", lambda e: self.send_command())
        self.input_field.focus()

        # 4. Voice Button
        self.voice_button = ctk.CTkButton(
            self.input_frame,
            text="🎤 Start Voice",
            command=self.toggle_voice,
            width=120,
            height=40,
            font=("Arial", 13),
            fg_color="#2B2B2B",  # Default dark
        )
        self.voice_button.grid(row=0, column=1, padx=(5, 10), pady=10)

        # Initialize Backend (Delayed to allow UI to load first)
        self.after(200, self.initialize_backend)

        # Handle window close strictly
        self.protocol("WM_DELETE_WINDOW", self.cleanup)

    def initialize_backend(self):
        """Initializes logic and voice in a way that won't freeze startup."""
        try:
            # Initialize Logic
            # We pass self.log_message which is now thread-safe
            self.logic = AssistantLogic(self.log_message)
            self.log_message("System: Logic Core Initialized.")
        except Exception as e:
            self.log_message(f"CRITICAL: Logic init failed: {e}")
            traceback.print_exc()

        try:
            # Initialize Voice
            self.voice_listener = VoiceListener(self.process_voice_command)
            self.log_message("System: Voice Core Initialized.")
        except Exception as e:
            self.log_message(f"CRITICAL: Voice init failed: {e}")

        self.log_message("-" * 40)
        self.log_message("Ready. Type 'help' or click Start Voice.")

    def log_message(self, message):
        """
        THREAD-SAFE LOGGING.
        This fixes the issue where text wouldn't appear or the app would crash
        when called from background threads (voice or logic).
        """
        if not self.is_running:
            return
        # Schedule the update on the main GUI thread
        self.after(0, self._internal_log, message)

    def _internal_log(self, message):
        """Actual UI update, strictly on main thread."""
        try:
            self.console.configure(state="normal")
            self.console.insert("end", f"{message}\n")
            self.console.see("end")
            self.console.configure(state="disabled")
        except Exception:
            pass

    def send_command(self):
        """Process text input."""
        cmd = self.input_field.get().strip()
        if not cmd:
            return

        self.input_field.delete(0, "end")
        self.log_message(f"\n> You: {cmd}")

        # Run in thread so UI doesn't freeze during search/processing
        threading.Thread(target=self._run_logic, args=(cmd,), daemon=True).start()

    def _run_logic(self, cmd):
        """Execute logic safely in background."""
        if not self.logic:
            self.log_message("Error: Logic core not loaded.")
            return

        try:
            # If user types exit, trigger cleanup from logic
            if cmd.lower() in ["exit", "quit", "bye"]:
                self.logic.execute_command(cmd)
                self.after(1000, self.cleanup)
                return

            # Execute standard command
            self.logic.execute_command(cmd)
        except Exception as e:
            self.log_message(f"Error executing command: {e}")
            print(f"Logic Error: {e}")

    def toggle_voice(self):
        """Toggle voice with visual feedback and safety checks."""
        if not self.voice_listener:
            self.log_message("Error: Voice module unavailable.")
            return

        # Disable button briefly to prevent spam clicking
        self.voice_button.configure(state="disabled")

        if self.voice_active:
            # STOPPING
            self.log_message("System: Stopping voice listener...")
            threading.Thread(target=self._stop_voice_thread, daemon=True).start()
        else:
            # STARTING
            self.log_message("System: Starting voice listener...")
            threading.Thread(target=self._start_voice_thread, daemon=True).start()

    def _start_voice_thread(self):
        try:
            self.voice_listener.start_listening()
            # Update UI from main thread
            self.after(0, lambda: self._update_voice_ui(True))
        except Exception as e:
            self.log_message(f"Error starting voice: {e}")
            self.after(0, lambda: self.voice_button.configure(state="normal"))

    def _stop_voice_thread(self):
        try:
            self.voice_listener.stop_listening()
            # Update UI from main thread
            self.after(0, lambda: self._update_voice_ui(False))
        except Exception as e:
            self.log_message(f"Error stopping voice: {e}")
            self.after(0, lambda: self.voice_button.configure(state="normal"))

    def _update_voice_ui(self, active):
        """Update button state safely."""
        self.voice_active = active
        if active:
            self.voice_button.configure(
                text="⏹️ Stop Voice",
                fg_color="#c0392b",  # Red
                state="normal",
            )
            self.log_message("[Mic Active]")
        else:
            self.voice_button.configure(
                text="🎤 Start Voice",
                fg_color="#2B2B2B",  # Dark
                state="normal",
            )
            self.log_message("[Mic Muted]")

    def process_voice_command(self, command):
        """Callback from voice listener."""
        if not self.is_running:
            return

        if command and command.strip():
            self.log_message(f"\n> Voice: {command}")
            # Run logic in a new thread, not the voice thread
            threading.Thread(target=self._run_logic, args=(command,), daemon=True).start()

    def cleanup(self):
        """Rigorous cleanup to ensure no zombie processes."""
        self.log_message("System: Shutting down...")
        self.is_running = False

        # 1. Stop Voice
        if self.voice_listener:
            try:
                self.voice_listener.stop_listening()
            except Exception:
                pass

        # 2. Destroy UI
        try:
            self.destroy()
        except Exception:
            pass

        # 3. Force Kill Python Process
        # This ensures all background threads (searching/listening) are killed instantly
        print("System exit forced.")
        sys.exit(0)


if __name__ == "__main__":
    try:
        app = AssistantUI()
        app.mainloop()
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as e:
        print(f"Fatal Startup Error: {e}")
        traceback.print_exc()
