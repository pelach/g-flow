#!/usr/bin/env bash
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/g-flow"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
SYMBOLIC_ICON_DIR="$HOME/.local/share/icons/hicolor/symbolic/apps"
SYSTEMD_DIR="$HOME/.config/systemd/user"
EXT_UUID="g-flow-bridge@pelach.github.com"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
NAUTILUS_EXT_DIR="$HOME/.local/share/nautilus-python/extensions"

uninstall() {
    echo "G-Flow eltávolítása..."
    systemctl --user stop g-flow-daemon.service 2>/dev/null || true
    systemctl --user disable g-flow-daemon.service 2>/dev/null || true
    pkill -f "flow.py --daemon" 2>/dev/null || true

    if command -v gnome-extensions >/dev/null 2>&1; then
        gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
    fi

    rm -f "$SYSTEMD_DIR/g-flow-daemon.service"
    rm -f "$BIN_DIR/flow"
    rm -f "$DESKTOP_DIR/io.github.pelach.gflow.desktop" "$DESKTOP_DIR/org.gnome.flow.desktop"
    rm -f "$ICON_DIR/io.github.pelach.gflow.svg" "$ICON_DIR/org.gnome.flow.svg"
    rm -f "$SYMBOLIC_ICON_DIR/io.github.pelach.gflow-symbolic.svg"
    rm -rf "$APP_DIR"
    rm -rf "$EXT_DIR"
    rm -f "$DESKTOP_DIR/io.github.pelach.GFlow.desktop"
    rm -f "$ICON_DIR/io.github.pelach.GFlow.svg"
    rm -f "$SYMBOLIC_ICON_DIR/io.github.pelach.GFlow-symbolic.svg"

    systemctl --user daemon-reload 2>/dev/null || true
    update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

    rm -f "$NAUTILUS_EXT_DIR/g_flow_nautilus.py"
    nautilus -q 2>/dev/null || true

    echo ""
    echo "G-Flow sikeresen eltávolítva! (A szabályaid megmaradtak itt: ~/.config/g-flow)"
}

if [ "$1" = "uninstall" ] || [ "$1" = "--uninstall" ]; then
    uninstall
    exit 0
fi

mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$SYMBOLIC_ICON_DIR" "$SYSTEMD_DIR" "$(dirname "$EXT_DIR")"

# Régi /usr/local/bin/flow figyelmeztetés, ha maradt korábbi tesztből
if [ -f "/usr/local/bin/flow" ]; then
    echo "Megjegyzés: /usr/local/bin/flow létezik. Ha az előbbre van a PATH-ban, törölheted: sudo rm /usr/local/bin/flow"
fi

rm -rf "$APP_DIR" "$EXT_DIR"

if [ "$1" = "--dev" ]; then
    echo "Fejlesztői mód: szimbolikus linkek létrehozása..."
    
    ln -s "$REPO_DIR" "$APP_DIR"
    if [ -d "$REPO_DIR/data/shell-bridge" ]; then
        ln -s "$REPO_DIR/data/shell-bridge" "$EXT_DIR"
    fi

    if [ -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" ]; then
        mkdir -p "$NAUTILUS_EXT_DIR"
        ln -sf "$REPO_DIR/data/nautilus/g_flow_nautilus.py" "$NAUTILUS_EXT_DIR/g_flow_nautilus.py"
    fi
else
    echo "Alkalmazás fájlok másolása ide: $APP_DIR..."
    mkdir -p "$APP_DIR"
    cp "$REPO_DIR/flow.py" "$APP_DIR/"
    cp -r "$REPO_DIR/g_flow" "$APP_DIR/"
    find "$APP_DIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

    if [ -d "$REPO_DIR/data/shell-bridge" ]; then
        echo "GNOME Shell híd-kiterjesztés telepítése ($EXT_UUID)..."
        mkdir -p "$EXT_DIR"
        cp -f "$REPO_DIR/data/shell-bridge/metadata.json" "$EXT_DIR/"
        cp -f "$REPO_DIR/data/shell-bridge/extension.js" "$EXT_DIR/"
    fi
    
    if [ -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" ]; then
        echo "Nautilus jobbklikkes bővítmény telepítése..."
        mkdir -p "$NAUTILUS_EXT_DIR"
        cp -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" "$NAUTILUS_EXT_DIR/"
    fi
fi

if [ -d "$REPO_DIR/data/shell-bridge" ] && command -v gnome-extensions >/dev/null 2>&1; then
    gnome-extensions enable "$EXT_UUID" 2>/dev/null || true
fi

# Futtatható parancs létrehozása (~/.local/bin/flow)
cat > "$BIN_DIR/flow" <<EOF
#!/usr/bin/env bash
exec python3 "$APP_DIR/flow.py" "\$@"
EOF
chmod +x "$BIN_DIR/flow"

# Ikonok és .desktop fájl telepítése
cp "$REPO_DIR/data/io.github.pelach.gflow.svg" "$ICON_DIR/"
if [ -f "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" ]; then
    cp "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" "$SYMBOLIC_ICON_DIR/"
fi
sed "s|^Exec=flow$|Exec=$BIN_DIR/flow|" "$REPO_DIR/data/io.github.pelach.gflow.desktop" > "$DESKTOP_DIR/io.github.pelach.gflow.desktop"

# Régi törlése
rm -f "$DESKTOP_DIR/io.github.pelach.GFlow.desktop"
rm -f "$ICON_DIR/io.github.pelach.GFlow.svg"
rm -f "$SYMBOLIC_ICON_DIR/io.github.pelach.GFlow-symbolic.svg"

update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

# Systemd user service telepítése és indítása
cp "$REPO_DIR/data/g-flow-daemon.service" "$SYSTEMD_DIR/"
systemctl --user daemon-reload

# Ha korábban kézzel indított daemon futott, leállítjuk, hogy a systemd vegye át
pkill -f "flow.py --daemon" 2>/dev/null || true
sleep 0.5

systemctl --user enable --now g-flow-daemon.service

echo ""
echo "G-Flow sikeresen telepítve!"
echo " - Alkalmazásindító: keresd a 'G-Flow' ikont a menüben"
echo " - Háttérszolgáltatás állapota: systemctl --user status g-flow-daemon.service"
echo " - Megjegyzés: a Shell híd (vágólap és ablakkezelés) aktiválásához egy kijelentkezés/bejelentkezés szükséges."