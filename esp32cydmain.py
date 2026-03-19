import customtkinter as ctk
import requests
import socket
import json
import threading
import time
import re
import os

CONFIG_FILE = "config.json"
SAMPLE_FILE = "esp32_sample.json"

class HardwareBridge(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("ESP32 Hardware Monitor Bridge")
        self.geometry("550x850")
        
        self.sensors_db = {"CPU_T": [], "CPU_L": [], "GPU_T": [], "GPU_L": [], 
                           "RAM": [], "Disk": [], "Network": [], "Misc": []}
        self.hw_names = {"CPU": "Unknown CPU", "GPU": "Unknown GPU"}
        self.running = False
        self.selectors = []

        self.setup_header()
        
        self.scroll_frame = ctk.CTkScrollableFrame(self, width=510, height=500)
        self.scroll_frame.pack(pady=10, padx=10, fill="both", expand=True)

        self.cpu_name_lbl = ctk.CTkLabel(self.scroll_frame, text="CPU: Detecting...", font=("Arial", 11, "italic"))
        self.cpu_name_lbl.pack()
        self.gpu_name_lbl = ctk.CTkLabel(self.scroll_frame, text="GPU: Detecting...", font=("Arial", 11, "italic"))
        self.gpu_name_lbl.pack()

        # --- Specific Labeled Layout ---
        self.add_sensor_row("CPU Temperature (v0):", "CPU_T")
        self.add_sensor_row("CPU Load % (v1):", "CPU_L")
        self.add_sensor_row("GPU Temperature (v2):", "GPU_T")
        self.add_sensor_row("GPU Load % (v3):", "GPU_L")
        self.add_sensor_row("RAM Load % (v4):", "RAM")
        self.add_sensor_row("RAM Used MB (v5):", "RAM")
        self.add_sensor_row("Network Up (v6):", "Network")
        self.add_sensor_row("Network Down (v7):", "Network")
        
        ctk.CTkLabel(self.scroll_frame, text="--- Storage Devices ---", font=("Arial", 13, "bold")).pack(pady=10)
        self.add_sensor_row("Disk 1", "Disk")
        self.add_sensor_row("Disk 2", "Disk")
        self.add_sensor_row("Disk 3", "Disk")
        self.add_sensor_row("Disk 4", "Disk")

        self.setup_footer()
        self.load_settings()
        self.after(1000, self.refresh_sensors)
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

    def add_sensor_row(self, label_text, category):
        row = ctk.CTkFrame(self.scroll_frame, fg_color="transparent")
        row.pack(fill="x", pady=2, padx=5)
        lbl = ctk.CTkLabel(row, text=label_text, width=160, anchor="w", font=("Arial", 12))
        lbl.pack(side="left")
        dd = ctk.CTkComboBox(row, values=["Scanning..."], width=300)
        dd.pack(side="left", padx=5)
        self.selectors.append({'category': category, 'widget': dd})

    def setup_header(self):
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(pady=10, padx=20, fill="x")
        ctk.CTkLabel(self.header, text="Network Settings", font=("Arial", 16, "bold")).pack()
        self.ip_frame = ctk.CTkFrame(self.header, fg_color="transparent")
        self.ip_frame.pack(pady=5)
        self.ip_entry = ctk.CTkEntry(self.ip_frame, placeholder_text="ESP32 IP", width=150)
        self.ip_entry.pack(side="left", padx=5)
        self.btn_ping = ctk.CTkButton(self.ip_frame, text="Test", width=50, command=self.test_connection)
        self.btn_ping.pack(side="left", padx=5)
        self.port_entry = ctk.CTkEntry(self.header, placeholder_text="8888", width=215)
        self.port_entry.pack(pady=5)

    def setup_footer(self):
        self.footer = ctk.CTkFrame(self, fg_color="transparent")
        self.footer.pack(pady=10, padx=20, fill="x")
        self.btn_toggle = ctk.CTkButton(self.footer, text="Start Transmission", command=self.toggle_stream, 
                                        fg_color="#2ecc71", height=40, font=("Arial", 14, "bold"))
        self.btn_toggle.pack(pady=5, fill="x")
        self.btn_sample = ctk.CTkButton(self.footer, text="Save Sample JSON", command=self.save_sample_json, fg_color="#34495e")
        self.btn_sample.pack(pady=5, fill="x")
        self.status_label = ctk.CTkLabel(self.footer, text="Status: Ready", text_color="gray")
        self.status_label.pack()

    def clean_hardware_name(self, name, hw_type):
        if hw_type == "GPU":
            name = re.sub(r'GeForce|NVIDIA|AMD|Radeon|(\(R\))', '', name, flags=re.IGNORECASE)
        elif hw_type == "CPU":
            name = re.sub(r'Core|Intel|AMD|Processor|CPU|(\(R\))|TM', '', name, flags=re.IGNORECASE)
        return " ".join(name.split())

    def clean_to_int(self, value_str):
        try:
            num = re.findall(r"[-+]?\d*\.\d+|\d+", str(value_str))
            return int(float(num[0])) if num else 0
        except: return 0

    def flatten_lhm(self, node, current_hw_type=None):
        text = node.get("Text", "")
        img = str(node.get("ImageURL", ""))
        
        if "cpu.png" in img:
            current_hw_type = "CPU"
            self.hw_names["CPU"] = self.clean_hardware_name(text, "CPU")
        elif any(x in img for x in ["nvidia.png", "amd.png", "ati.png"]):
            current_hw_type = "GPU"
            self.hw_names["GPU"] = self.clean_hardware_name(text, "GPU")
        elif "Generic Memory" in text or "ram.png" in img:
            current_hw_type = "RAM"
        elif "hdd.png" in img:
            current_hw_type = "Disk"
        elif "Ethernet" in text or "Wi-Fi" in text:
            current_hw_type = "Network"

        if "Value" in node and "SensorId" in node:
            sensor_id, sensor_text = node["SensorId"], node["Text"]
            val_str = str(node["Value"])
            if any(x in sensor_text.upper() for x in ["VOLT", "VCORE", "WATT", "AMP"]) or val_str.endswith("V"):
                return 

            entry = f"{sensor_text} [{sensor_id}]: {node['Value']}"
            
            if current_hw_type == "CPU":
                if "°C" in val_str: self.sensors_db["CPU_T"].append(entry)
                elif "%" in val_str: self.sensors_db["CPU_L"].append(entry)
                else: self.sensors_db["Misc"].append(entry)
            elif current_hw_type == "GPU":
                if "°C" in val_str: self.sensors_db["GPU_T"].append(entry)
                elif "%" in val_str: self.sensors_db["GPU_L"].append(entry)
                else: self.sensors_db["Misc"].append(entry)
            elif current_hw_type in self.sensors_db:
                self.sensors_db[current_hw_type].append(entry)
            else:
                self.sensors_db["Misc"].append(entry)

        if "Children" in node:
            for child in node["Children"]:
                self.flatten_lhm(child, current_hw_type)

    def refresh_sensors(self):
        try:
            r = requests.get("http://localhost:8085/data.json", timeout=3).json()
            for key in self.sensors_db: self.sensors_db[key] = [] 
            self.flatten_lhm(r)
            self.cpu_name_lbl.configure(text=f"CPU: {self.hw_names['CPU']}")
            self.gpu_name_lbl.configure(text=f"GPU: {self.hw_names['GPU']}")

            for i, item in enumerate(self.selectors):
                cat = item['category']
                vals = sorted(list(set(self.sensors_db[cat]))) if self.sensors_db[cat] else ["None Found"]
                item['widget'].configure(values=vals)
                saved_val = self.saved_selections[i] if i < len(self.saved_selections) else ""
                if saved_val:
                    sid_m = re.search(r'\[(.*?)\]', saved_val)
                    if sid_m:
                        match = next((v for v in vals if sid_m.group(1) in v), None)
                        if match: item['widget'].set(match)
                else: item['widget'].set(vals[0])
            self.status_label.configure(text="Sensors Synced", text_color="#2ecc71")
        except: self.status_label.configure(text="LHM Not Found", text_color="red")

    def get_current_packet(self):
        try:
            r = requests.get("http://localhost:8085/data.json", timeout=1).json()
            live_map = {}
            def walk(n):
                if "SensorId" in n and "Value" in n: live_map[n['SensorId']] = n['Value']
                for c in n.get("Children", []): walk(c)
            walk(r)

            packet = {"cpu": self.hw_names["CPU"], "gpu": self.hw_names["GPU"]}
            
            # v0 to v7
            for i in range(8):
                sid = re.search(r'\[(.*?)\]', self.selectors[i]['widget'].get())
                packet[f"v{i}"] = self.clean_to_int(live_map.get(sid.group(1), "0")) if sid else 0

            # --- Disk Indexing: Sends "Disk 0", "Disk 1", etc. ---
            d_idx = 8
            disk_count = 0
            for i in range(8, 12):
                sid = re.search(r'\[(.*?)\]', self.selectors[i]['widget'].get())
                packet[f"v{d_idx}"] = f"Disk {disk_count}" # The string label
                packet[f"v{d_idx+1}"] = self.clean_to_int(live_map.get(sid.group(1), "0")) if sid else 0
                d_idx += 2
                disk_count += 1
            return packet
        except: return None

    def save_settings(self):
        with open(CONFIG_FILE, "w") as f:
            json.dump({"ip": self.ip_entry.get(),"port": self.port_entry.get(),"selected": [s['widget'].get() for s in self.selectors]}, f, indent=4)

    def load_settings(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r") as f:
                    data = json.load(f)
                    self.ip_entry.insert(0, data.get("ip", ""))
                    self.port_entry.insert(0, data.get("port", "8888"))
                    self.saved_selections = data.get("selected", [])
            except: pass

    def save_sample_json(self):
        p = self.get_current_packet()
        if p:
            with open(SAMPLE_FILE, "w") as f: json.dump(p, f, indent=4)
            self.status_label.configure(text="Sample Saved", text_color="#3498db")

    def test_connection(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(1.0)
            s.sendto(b"__PING__", (self.ip_entry.get(), int(self.port_entry.get())))
            if s.recvfrom(1024)[0].decode() == "__PONG__": self.status_label.configure(text="OK", text_color="#2ecc71")
            s.close()
        except: self.status_label.configure(text="Failed", text_color="red")

    def toggle_stream(self):
        if not self.running:
            self.running = True; self.save_settings()
            self.btn_toggle.configure(text="Stop", fg_color="#e74c3c")
            threading.Thread(target=self.stream_loop, daemon=True).start()
        else:
            self.running = False; self.btn_toggle.configure(text="Start", fg_color="#2ecc71")

    def stream_loop(self):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        while self.running:
            p = self.get_current_packet()
            if p:
                try: udp.sendto(json.dumps(p).encode('utf-8'), (self.ip_entry.get(), int(self.port_entry.get())))
                except: pass
            time.sleep(1)

    def on_closing(self): self.save_settings(); self.destroy()

if __name__ == "__main__":
    app = HardwareBridge(); app.mainloop()