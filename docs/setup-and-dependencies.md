# Setup & Dependencies — Inky Impression 7.3" Controller

Target hardware: **Raspberry Pi Zero 2 W** (~415 MiB RAM) with **Pimoroni Inky Impression 7.3" (Spectra 6, 800x480)** running Raspberry Pi OS.

## 1. System Packages (apt)
Install OS-level tools and libraries required for SVG rendering, GPIO access, and Git workflows:

    sudo apt update && sudo apt install -y librsvg2-bin python3-libgpiod gpiod git

## 2. Rebuild the Python Virtual Environment (pimoroni)
Recreate ~/.virtualenvs/pimoroni (with --system-site-packages if using system gpiod/inky bindings) and install dependencies from requirements.txt:

    python3 -m venv --system-site-packages ~/.virtualenvs/pimoroni
    ~/.virtualenvs/pimoroni/bin/pip install --upgrade pip
    ~/.virtualenvs/pimoroni/bin/pip install -r ~/pictureframe/requirements.txt

## 3. Swap & Memory Tuning (Pi Zero 2 W)
Combine ZRAM with a 1 GB disk-backed swapfile and conservative swappiness:

    sudo fallocate -l 1G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon --priority 10 /swapfile
    echo '/swapfile none swap sw,pri=10 0 0' | sudo tee -a /etc/fstab
    echo 'vm.swappiness=20' | sudo tee /etc/sysctl.d/99-swappiness.conf
    sudo sysctl -p /etc/sysctl.d/99-swappiness.conf

## 4. Systemd Service Overrides
Keep pictureframe-web.service bounded in memory and give it scheduling priority over background pictureframe.service renders:

    sudo mkdir -p /etc/systemd/system/pictureframe-web.service.d
    printf '[Service]\nMemoryHigh=180M\nMemoryMax=240M\n' | sudo tee /etc/systemd/system/pictureframe-web.service.d/memory.conf

    sudo mkdir -p /etc/systemd/system/pictureframe.service.d
    printf '[Service]\nNice=10\nIOSchedulingClass=best-effort\nIOSchedulingPriority=6\n' | sudo tee /etc/systemd/system/pictureframe.service.d/nice.conf

    sudo systemctl daemon-reload
    sudo systemctl restart pictureframe-web.service pictureframe.service

## 5. Optional Remote Access
Install Tailscale or ZeroTier on the Pi so you can reach /, /now, and /drop remotely without port forwarding.

## 6. Friendly Local URL (http://frame.local/) & Port 80 Redirect
Set the Pi's hostname to frame so Avahi mDNS resolves frame.local on the LAN, update /etc/hosts, and forward port 80 to Flask on port 5000:

    sudo hostnamectl set-hostname frame
    sudo sed -i 's/127\.0\.1\.1.*raspberrypi/127.0.1.1\tframe/' /etc/hosts
    sudo systemctl restart avahi-daemon

    sudo iptables -t nat -A PREROUTING -p tcp --dport 80 -j REDIRECT --to-port 5000
    sudo apt install -y iptables-persistent
    sudo netfilter-persistent save

Once active, opening http://frame.local/ automatically serves the Studio on port 80 and sets the Phone Guest Drop QR code to http://frame.local/drop.
