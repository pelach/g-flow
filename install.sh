#!/usr/bin/env bash
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Rendszer-szintű útvonalak (100%-ban kompatibilis a leendő .deb struktúrával)
APP_DIR="/usr/share/g-flow"
BIN_DIR="/usr/bin"
DESKTOP_DIR="/usr/share/applications"
ICON_DIR="/usr/share/icons/hicolor/scalable/apps"
SYMBOLIC_ICON_DIR="/usr/share/icons/hicolor/symbolic/apps"
SEARCH_DIR="/usr/share/gnome-shell/search-providers"
EXT_UUID="g-flow-bridge@pelach.github.com"
EXT_DIR="/usr/share/gnome-shell/extensions/$EXT_UUID"
NAUTILUS_EXT_DIR="/usr/share/nautilus-python/extensions"
SYSTEMD_DIR="/usr/lib/systemd/user"

if [ "$EUID" -eq 0 ]; then
    echo "Hiba: Ne futtasd a teljes scriptet sudo-val, mert a user systemd és GNOME kiterjesztések a saját fiókodhoz kellenek!"
    echo "Futtasd simán így: ./install.sh (a script bekéri a sudo jelszót, ahol szükséges)"
    exit 1
fi

uninstall() {
    echo "G-Flow eltávolítása..."
    systemctl --user stop g-flow-daemon.service 2>/dev/null || true
    systemctl --user disable g-flow-daemon.service 2>/dev/null || true
    pkill -f "flow.py --daemon" 2>/dev/null || true

    if command -v gnome-extensions >/dev/null 2>&1; then
        gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
    fi

    # Régi felhasználói (~/.local és ~/.config) maradványok törlése
    rm -f "$HOME/.config/systemd/user/g-flow-daemon.service"
    rm -rf "$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
    rm -f "$HOME/.local/share/nautilus-python/extensions/g_flow_nautilus.py"
    rm -rf "$HOME/.local/share/g-flow"
    rm -f "$HOME/.local/bin/flow"
    rm -f "$HOME/.local/share/applications/io.github.pelach.gflow.desktop"
    rm -f "$HOME/.local/share/gnome-shell/search-providers/io.github.pelach.gflow.search-provider.ini"

    # Rendszer-szintű fájlok törlése
    sudo rm -f "$BIN_DIR/flow" "/usr/local/bin/flow"
    sudo rm -f "$DESKTOP_DIR/io.github.pelach.gflow.desktop" "$DESKTOP_DIR/org.gnome.flow.desktop" "$DESKTOP_DIR/io.github.pelach.GFlow.desktop"
    sudo rm -f "$ICON_DIR/io.github.pelach.gflow.svg" "$ICON_DIR/org.gnome.flow.svg" "$ICON_DIR/io.github.pelach.GFlow.svg"
    sudo rm -f "$SYMBOLIC_ICON_DIR/io.github.pelach.gflow-symbolic.svg" "$SYMBOLIC_ICON_DIR/io.github.pelach.GFlow-symbolic.svg"
    sudo rm -f "$SEARCH_DIR/io.github.pelach.gflow.search-provider.ini"
    sudo rm -f "$NAUTILUS_EXT_DIR/g_flow_nautilus.py"
    sudo rm -f "$SYSTEMD_DIR/g-flow-daemon.service"
    sudo rm -rf "$EXT_DIR"
    sudo rm -rf "$APP_DIR"

    systemctl --user daemon-reload 2>/dev/null || true
    sudo update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
    sudo gtk-update-icon-cache -f -t "/usr/share/icons/hicolor" 2>/dev/null || true
    nautilus -q 2>/dev/null || true

    echo ""
    echo "G-Flow sikeresen eltávolítva! (A szabályaid megmaradtak itt: ~/.config/g-flow)"
}

if [ "$1" = "uninstall" ] || [ "$1" = "--uninstall" ]; then
    uninstall
    exit 0
fi

# Rendszer-szintű jogosultság kérése előre
sudo -v

# Korábbi felhasználói szintű telepítés maradványainak takarítása, hogy ne ütközzenek a rendszer-szintűvel
rm -rf "$HOME/.local/share/g-flow" "$HOME/.local/bin/flow" \
       "$HOME/.local/share/applications/io.github.pelach.gflow.desktop" \
       "$HOME/.local/share/gnome-shell/search-providers/io.github.pelach.gflow.search-provider.ini" \
       "$HOME/.local/share/gnome-shell/extensions/$EXT_UUID" \
       "$HOME/.local/share/nautilus-python/extensions/g_flow_nautilus.py" \
       "$HOME/.config/systemd/user/g-flow-daemon.service"

sudo mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$SYMBOLIC_ICON_DIR" \
              "$SEARCH_DIR" "$(dirname "$EXT_DIR")" "$NAUTILUS_EXT_DIR" "$SYSTEMD_DIR"

sudo rm -rf "$APP_DIR" "$EXT_DIR"

if [ "$1" = "--dev" ]; then
    echo "Fejlesztői mód: szimbolikus linkek létrehozása..."

    sudo ln -s "$REPO_DIR" "$APP_DIR"
    if [ -d "$REPO_DIR/data/shell-bridge" ]; then
        sudo ln -s "$REPO_DIR/data/shell-bridge" "$EXT_DIR"
    fi

    if [ -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" ]; then
        sudo ln -sf "$REPO_DIR/data/nautilus/g_flow_nautilus.py" "$NAUTILUS_EXT_DIR/g_flow_nautilus.py"
    fi
else
    echo "Alkalmazás fájlok másolása ide: $APP_DIR..."
    sudo mkdir -p "$APP_DIR"
    sudo cp "$REPO_DIR/flow.py" "$APP_DIR/"
    sudo cp -r "$REPO_DIR/g_flow" "$APP_DIR/"
    sudo find "$APP_DIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

    if [ -d "$REPO_DIR/data/shell-bridge" ]; then
        echo "GNOME Shell híd-kiterjesztés telepítése ($EXT_UUID)..."
        sudo mkdir -p "$EXT_DIR"
        sudo cp -f "$REPO_DIR/data/shell-bridge/metadata.json" "$EXT_DIR/"
        sudo cp -f "$REPO_DIR/data/shell-bridge/extension.js" "$EXT_DIR/"
    fi

    if [ -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" ]; then
        echo "Nautilus jobbklikkes bővítmény telepítése..."
        sudo cp -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" "$NAUTILUS_EXT_DIR/"
    fi
fi

if [ -d "$REPO_DIR/data/shell-bridge" ] && command -v gnome-extensions >/dev/null 2>&1; then
    gnome-extensions enable "$EXT_UUID" 2>/dev/null || true
fi

# Futtatható parancs létrehozása (/usr/bin/flow)
sudo tee "$BIN_DIR/flow" >/dev/null <<EOF
#!/usr/bin/env bash
exec python3 "$APP_DIR/flow.py" "\$@"
EOF
sudo chmod +x "$BIN_DIR/flow"

# Ikonok és .desktop fájl telepítése rendszer-szintre
sudo cp "$REPO_DIR/data/io.github.pelach.gflow.svg" "$ICON_DIR/"
if [ -f "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" ]; then
    sudo cp "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" "$SYMBOLIC_ICON_DIR/"
fi
sed "s|^Exec=flow$|Exec=$BIN_DIR/flow|" "$REPO_DIR/data/io.github.pelach.gflow.desktop" | sudo tee "$DESKTOP_DIR/io.github.pelach.gflow.desktop" >/dev/null

# Régi nagybetűs fájlok törlése
sudo rm -f "$DESKTOP_DIR/io.github.pelach.GFlow.desktop"
sudo rm -f "$ICON_DIR/io.github.pelach.GFlow.svg"
sudo rm -f "$SYMBOLIC_ICON_DIR/io.github.pelach.GFlow-symbolic.svg"

# GNOME Shell Search Provider telepítése
if [ -f "$REPO_DIR/data/io.github.pelach.gflow.search-provider.ini" ]; then
    sudo cp -f "$REPO_DIR/data/io.github.pelach.gflow.search-provider.ini" "$SEARCH_DIR/"
fi

sudo update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
sudo gtk-update-icon-cache -f -t "/usr/share/icons/hicolor" 2>/dev/null || true

# Systemd user service telepítése rendszer-szintre (/usr/lib/systemd/user/) és indítása
sed "s|^ExecStart=.*|ExecStart=$BIN_DIR/flow --daemon|" "$REPO_DIR/data/g-flow-daemon.service" | sudo tee "$SYSTEMD_DIR/g-flow-daemon.service" >/dev/null
systemctl --user daemon-reload

# Ha korábban kézzel indított daemon futott, leállítjuk, hogy a systemd vegye át
pkill -f "flow.py --daemon" 2>/dev/null || true
sleep 0.5

systemctl --user enable --now g-flow-daemon.service

echo ""
echo "G-Flow sikeresen telepítve!"
echo " - Alkalmazásindító: keresd a 'G-Flow' ikont a menüben"
echo " - Háttérszolgáltatás állapota: systemctl --user status g-flow-daemon.service"
echo " - Megjegyzés: a Shell híd és a rendszerkeresés aktiválásához egy kijelentkezés/bejelentkezés szükséges."