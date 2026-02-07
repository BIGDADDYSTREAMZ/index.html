import os
import pyttsx3
import webbrowser
import time
import threading
import platform
import queue
import urllib.parse
import urllib.request
import re
import winreg
import datetime
import json

# --- OPTIONAL IMPORTS ---
try:
    import speech_recognition as sr
    HAS_MIC = True
except ImportError:
    HAS_MIC = False

try:
    import wikipedia
    import pyautogui
except ImportError:
    pass


class AssistantLogic:
    def __init__(self, log_callback, ui_reference=None):
        self.log_callback = log_callback
        self.ui = ui_reference
        self.is_windows = platform.system() == "Windows"

        # --- VOICE SETUP ---
        self.speech_queue = queue.Queue()
        try:
            self.engine = pyttsx3.init()
            # Slow down speech slightly for clarity
            self.engine.setProperty("rate", 160)
            threading.Thread(target=self._speech_worker, daemon=True).start()
        except Exception as e:
            self.engine = None
            self.log_callback(f"Warning: Voice engine failed: {e}")

        # --- MIC SETUP ---
        if HAS_MIC:
            self.recognizer = sr.Recognizer()

        # --- GAME DATA ---
        self.all_games = {}
        self.seen_fingerprints = set()

        # Start Scanners
        threading.Thread(target=self._scan_libraries, daemon=True).start()

    def _get_fingerprint(self, name):
        clean = name.lower()
        clean = re.sub(r"[^a-z0-9]", "", clean)
        return clean

    def _scan_libraries(self):
        self._scan_desktop()
        self._scan_steam()
        if self.ui:
            self.ui.populate_game_list(self.all_games)

    def _scan_desktop(self):
        try:
            user_profile = os.path.expanduser("~")
            possible_paths = [
                os.path.join(user_profile, "Desktop", "Games"),
                os.path.join(user_profile, "OneDrive", "Desktop", "Games"),
            ]

            junk_words = [
                "install",
                "setup",
                "update",
                "patch",
                "crash",
                "report",
                "helper",
                "redist",
                "directx",
                "vcredist",
                "framework",
                "config",
                "settings",
                "uninstall",
                "dxsetup",
                "bootstrapper",
                "launcher",
                "handler",
                "cleanup",
                "repair",
                "enro",
            ]

            for games_folder in possible_paths:
                if not os.path.exists(games_folder):
                    continue
                for root, dirs, files in os.walk(games_folder):
                    for file in files:
                        if file.lower().endswith((".exe", ".lnk", ".url")):
                            raw_name = file.rsplit(".", 1)[0]
                            lower_name = raw_name.lower()
                            if any(junk in lower_name for junk in junk_words):
                                continue

                            fingerprint = self._get_fingerprint(raw_name)
                            if fingerprint not in self.seen_fingerprints:
                                self.seen_fingerprints.add(fingerprint)
                                full_path = os.path.join(root, file)
                                self.all_games[raw_name] = full_path
        except Exception:
            pass

    def _scan_steam(self):
        try:
            try:
                key = winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\WOW6432Node\Valve\Steam",
                )
                steam_path = winreg.QueryValueEx(key, "InstallPath")[0]
                winreg.CloseKey(key)
            except Exception:
                steam_path = r"C:\Program Files (x86)\Steam"
            if not os.path.exists(steam_path):
                return

            library_folders = [steam_path]
            vdf_path = os.path.join(steam_path, "steamapps", "libraryfolders.vdf")
            if os.path.exists(vdf_path):
                with open(vdf_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                    library_folders.extend(re.findall(r'"path"\s+"(.+?)"', content))

            junk_apps = [
                "steamworks",
                "common redist",
                "shared",
                "tool",
                "server",
                "sdk",
                "wallpaper engine",
            ]
            for lib in library_folders:
                lib = lib.replace("\\\\", "\\")
                apps_path = os.path.join(lib, "steamapps")
                if not os.path.exists(apps_path):
                    continue
                for file in os.listdir(apps_path):
                    if file.endswith(".acf"):
                        try:
                            with open(
                                os.path.join(apps_path, file),
                                "r",
                                encoding="utf-8",
                                errors="ignore",
                            ) as f:
                                data = f.read()
                                name_match = re.search(r'"name"\s+"(.+?)"', data)
                                id_match = re.search(r'"appid"\s+"(\d+)"', data)
                                if name_match and id_match:
                                    raw_name = name_match.group(1)
                                    if any(junk in raw_name.lower() for junk in junk_apps):
                                        continue
                                    fingerprint = self._get_fingerprint(raw_name)
                                    if fingerprint not in self.seen_fingerprints:
                                        self.seen_fingerprints.add(fingerprint)
                                        display_name = re.sub(r"™|®", "", raw_name).strip()
                                        self.all_games[display_name] = id_match.group(1)
                        except Exception:
                            pass
        except Exception:
            pass

    def _find_in_start_menu(self, app_name):
        search_paths = [
            os.path.join(
                os.getenv("PROGRAMDATA"), r"Microsoft\Windows\Start Menu\Programs"
            ),
            os.path.join(
                os.getenv("APPDATA"), r"Microsoft\Windows\Start Menu\Programs"
            ),
        ]
        for path in search_paths:
            if not os.path.exists(path):
                continue
            for root, dirs, files in os.walk(path):
                for file in files:
                    if app_name in file.lower() and file.lower().endswith(".lnk"):
                        return os.path.join(root, file)
        return None

    def _launch_safe(self, target, is_url=False):
        try:
            if is_url:
                webbrowser.open(target)
            else:
                os.startfile(target)
            return True
        except Exception:
            return False

    def _speech_worker(self):
        while True:
            text = self.speech_queue.get()
            if text is None:
                break
            try:
                if self.engine:
                    self.engine.say(text)
                    self.engine.runAndWait()
            except Exception:
                pass
            self.speech_queue.task_done()

    def speak(self, text):
        self.log_callback(f"Assistant: {text}")
        if self.engine:
            self.speech_queue.put(text)

    # --- LISTENING LOGIC ---
    def listen_command(self):
        if not HAS_MIC:
            self.log_callback("Error: Speech libraries missing.")
            return

        with sr.Microphone() as source:
            try:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio = self.recognizer.listen(source, timeout=5)
                text = self.recognizer.recognize_google(audio)
                if self.ui:
                    self.ui.run_cmd(text)
            except sr.WaitTimeoutError:
                self.log_callback("Listening timed out.")
            except sr.UnknownValueError:
                self.log_callback("I didn't catch that.")
            except Exception as e:
                self.log_callback(f"Mic Error: {e}")

    # --- COMMANDS ---
    def execute_command(self, text):
        if not text:
            return
        cmd = text.lower().strip()
        cmd = cmd.replace("ark", "arc")

        try:
            # 1. HELP MENU
            if cmd == "help" or "what can you do" in cmd:
                help_text = (
                    "1. GAMES: 'Play [Game]'\n"
                    "2. SYSTEM: 'Run Cleaner'\n"
                    "3. MEDIA: 'Open Music', 'Next Song'\n"
                    "4. INFO: 'Time', 'Weather', 'Who is [Name]'"
                )
                self.log_callback(help_text)
                self.speak(
                    "I can launch games, play music, clean your PC, and answer questions."
                )
                return

            # 2. RUN CLEANER
            if "cleaner" in cmd or "clean pc" in cmd or "clean my pc" in cmd:
                self.speak("Running system cleaner...")
                user_desktop = os.path.join(os.path.expanduser("~"), "Desktop")
                potential_paths = [
                    os.path.join(user_desktop, "DeepClean", "RunCleaner.bat"),
                    r"E:\DeepClean\RunCleaner.bat",
                    os.path.join(user_desktop, "DeepClean", "cleaner.ps1"),
                ]
                found = False
                for path in potential_paths:
                    if os.path.exists(path):
                        self.speak(f"Launching {os.path.basename(path)}...")
                        self._launch_safe(path)
                        found = True
                        break
                if not found:
                    self.speak("Cleaner not found.")
                return

            # 3. YOUTUBE MUSIC
            if "open music" in cmd or "open youtube music" in cmd:
                self.speak("Opening YouTube Music...")
                self._launch_safe("https://music.youtube.com", True)
                return

            # 4. MEDIA CONTROL
            if cmd in ["pause", "resume", "play", "stop music"]:
                pyautogui.press("playpause")
                self.speak("Done.")
                return
            if "next song" in cmd or "skip song" in cmd:
                pyautogui.press("nexttrack")
                self.speak("Skipping.")
                return
            if "previous song" in cmd:
                pyautogui.press("prevtrack")
                return
            if "volume up" in cmd:
                pyautogui.press("volumeup")
                pyautogui.press("volumeup")
                return
            if "volume down" in cmd:
                pyautogui.press("volumedown")
                pyautogui.press("volumedown")
                return
            if "mute" in cmd:
                pyautogui.press("volumemute")
                return

            # 5. WEATHER (FIXED FOR MINUS SIGNS)
            if "weather" in cmd:
                city = (
                    cmd.replace("weather", "")
                    .replace(" in ", "")
                    .replace("check", "")
                    .strip()
                )

                # If no city or just "Terrigal", force Terrigal, Australia
                if city == "" or city == "terrigal":
                    search_location = "Terrigal,Australia"
                else:
                    search_location = city

                self.speak(f"Checking weather for {search_location}...")

                # Encode the city for URL (handles spaces)
                encoded_city = urllib.parse.quote(search_location)
                url = f"https://wttr.in/{encoded_city}?format=3&m"

                try:
                    # User-Agent is REQUIRED to stop errors
                    req = urllib.request.Request(
                        url,
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    with urllib.request.urlopen(req) as response:
                        weather_data = response.read().decode("utf-8").strip()

                        # CLEANING THE DATA
                        clean_text = weather_data.replace("+", "")

                        # --- THE FIX FOR "4 Deg Minus" ---
                        # If the text contains "-", replace it with "minus "
                        # This turns "-4" into "minus 4"
                        if "-" in clean_text:
                            clean_text = clean_text.replace("-", "minus ")

                        self.speak(f"Report: {clean_text}")
                except Exception as e:
                    self.log_callback(f"Weather Error: {e}")
                    self.speak("I couldn't connect to the weather service.")
                return

            # 6. TIME & DATE
            if "time" in cmd:
                self.speak(f"It is {datetime.datetime.now().strftime('%I:%M %p')}")
                return
            if "date" in cmd or "day" in cmd:
                self.speak(
                    f"Today is {datetime.datetime.now().strftime('%A, %B %d')}"
                )
                return

            # 7. WIKIPEDIA
            if "who is" in cmd or "what is" in cmd:
                topic = cmd.replace("who is", "").replace("what is", "").strip()
                if topic:
                    self.speak(f"Searching database for {topic}...")
                    try:
                        search_results = wikipedia.search(topic, results=1)

                        if search_results:
                            best_match = search_results[0]
                            summary = wikipedia.summary(
                                best_match, sentences=2, auto_suggest=False
                            )
                            self.speak(summary)
                        else:
                            self.speak("I couldn't find any information on that.")

                    except wikipedia.exceptions.DisambiguationError:
                        self.speak("There are too many results. Be more specific.")
                    except wikipedia.exceptions.PageError:
                        self.speak("Page not found.")
                    except Exception as e:
                        self.log_callback(f"Wiki Error: {e}")
                        self.speak("Database error.")
                return

            # 8. GAME LAUNCHER
            if "play" in cmd:
                search_game = cmd.replace("play", "").strip()
                search_fingerprint = self._get_fingerprint(search_game)
                self.speak(f"Looking for {search_game}...")

                for name, target in self.all_games.items():
                    if self._get_fingerprint(name) == search_fingerprint:
                        self.speak(f"Launching {name}...")
                        if "steam://" in str(target) or str(target).isdigit():
                            self._launch_safe(f"steam://rungameid/{target}")
                        else:
                            self._launch_safe(target)
                        return

                for name, target in self.all_games.items():
                    if search_fingerprint in self._get_fingerprint(name):
                        self.speak(f"Found {name}. Launching...")
                        if "steam://" in str(target) or str(target).isdigit():
                            self._launch_safe(f"steam://rungameid/{target}")
                        else:
                            self._launch_safe(target)
                        return
                self.speak(f"Could not find {search_game}.")
                return

            # 9. OPEN APPS / WEB
            if "youtube" in cmd:
                query = cmd.replace("youtube", "").replace("search", "").strip()
                if not query:
                    self._launch_safe("https://www.youtube.com", True)
                else:
                    self.speak("Searching YouTube...")
                    self._launch_safe(
                        f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}",
                        True,
                    )
                return

            if "google" in cmd:
                query = cmd.replace("google", "").replace("search", "").strip()
                if not query:
                    self._launch_safe("https://google.com", True)
                else:
                    self.speak(f"Googling {query}")
                    self._launch_safe(
                        f"https://google.com/search?q={urllib.parse.quote_plus(query)}",
                        True,
                    )
                return

            if cmd.startswith("open "):
                target = cmd.replace("open ", "").strip()
                self.speak(f"Opening {target}")
                shortcut = self._find_in_start_menu(target)
                if shortcut:
                    self._launch_safe(shortcut)
                    return
                try:
                    os.startfile(target)
                except Exception:
                    self.speak(f"I couldn't find {target}.")
                return

            # 10. SYSTEM OPS
            if cmd in ["stop", "exit", "quit", "close assistant"]:
                self.speak("Goodbye.")
                time.sleep(1)
                os._exit(0)
            if "shutdown" in cmd:
                self.speak("Shutting down in 5s.")
                time.sleep(5)
                os.system("shutdown /s /t 0")

            self.speak("I didn't understand.")

        except Exception as e:
            self.log_callback(f"Error: {e}")
            self.speak("Something went wrong.")
