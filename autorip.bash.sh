# 1. Notify systemd that a new service file exists
sudo systemctl daemon-reload

# 2. Enable it to launch automatically on boot
sudo systemctl enable autorip.service

# 3. Start the service immediately without rebooting
sudo systemctl start autorip.service

# 4. montitor service 
systemctl status autorip.service

# 5. check output 
journalctl -u autorip.service -f
