#!/usr/bin/env bash
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="g-flow"
VERSION="${1:-1.0.0}"
ARCH="all"
BUILD_ROOT="$REPO_DIR/build"
PKG_DIR="$BUILD_ROOT/${PKG_NAME}_${VERSION}_${ARCH}"
EXT_UUID="g-flow-bridge@pelach.github.com"

echo "G-Flow .deb csomag építése (v$VERSION)..."

rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR/DEBIAN" \
         "$PKG_DIR/usr/bin" \
         "$PKG_DIR/usr/share/g-flow" \
         "$PKG_DIR/usr/share/applications" \
         "$PKG_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$PKG_DIR/usr/share/icons/hicolor/symbolic/apps" \
         "$PKG_DIR/usr/share/gnome-shell/search-providers" \
         "$PKG_DIR/usr/share/gnome-shell/extensions/$EXT_UUID" \
         "$PKG_DIR/usr/share/nautilus-python/extensions" \
         "$PKG_DIR/usr/lib/systemd/user"

# Alkalmazás fájlok másolása
cp "$REPO_DIR/flow.py" "$PKG_DIR/usr/share/g-flow/"
cp -r "$REPO_DIR/g_flow" "$PKG_DIR/usr/share/g-flow/"
find "$PKG_DIR/usr/share/g-flow" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

if [ -d "$REPO_DIR/data/icons" ]; then
    mkdir -p "$PKG_DIR/usr/share/g-flow/data"
    cp -r "$REPO_DIR/data/icons" "$PKG_DIR/usr/share/g-flow/data/"
fi

# Futtatható parancs (/usr/bin/flow)
cat > "$PKG_DIR/usr/bin/flow" <<'EOF'
#!/usr/bin/env bash
exec python3 "/usr/share/g-flow/flow.py" "$@"
EOF
chmod 0755 "$PKG_DIR/usr/bin/flow"

# Ikonok, .desktop, Search Provider, Shell híd, Nautilus és systemd unit
cp "$REPO_DIR/data/io.github.pelach.gflow.svg" "$PKG_DIR/usr/share/icons/hicolor/scalable/apps/"
if [ -f "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" ]; then
    cp "$REPO_DIR/data/io.github.pelach.gflow-symbolic.svg" "$PKG_DIR/usr/share/icons/hicolor/symbolic/apps/"
fi

sed "s|^Exec=flow$|Exec=/usr/bin/flow|" "$REPO_DIR/data/io.github.pelach.gflow.desktop" > "$PKG_DIR/usr/share/applications/io.github.pelach.gflow.desktop"

if [ -f "$REPO_DIR/data/io.github.pelach.gflow.search-provider.ini" ]; then
    cp "$REPO_DIR/data/io.github.pelach.gflow.search-provider.ini" "$PKG_DIR/usr/share/gnome-shell/search-providers/"
fi

if [ -d "$REPO_DIR/data/shell-bridge" ]; then
    cp "$REPO_DIR/data/shell-bridge/metadata.json" "$PKG_DIR/usr/share/gnome-shell/extensions/$EXT_UUID/"
    cp "$REPO_DIR/data/shell-bridge/extension.js" "$PKG_DIR/usr/share/gnome-shell/extensions/$EXT_UUID/"
fi

if [ -f "$REPO_DIR/data/nautilus/g_flow_nautilus.py" ]; then
    cp "$REPO_DIR/data/nautilus/g_flow_nautilus.py" "$PKG_DIR/usr/share/nautilus-python/extensions/"
fi

sed "s|^ExecStart=.*|ExecStart=/usr/bin/flow --daemon|" "$REPO_DIR/data/g-flow-daemon.service" > "$PKG_DIR/usr/lib/systemd/user/g-flow-daemon.service"

# Installed-Size kiszámítása KB-ban
INSTALLED_SIZE=$(du -sk "$PKG_DIR/usr" | cut -f1)

# DEBIAN/control létrehozása
cat > "$PKG_DIR/DEBIAN/control" <<EOF
Package: $PKG_NAME
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Installed-Size: $INSTALLED_SIZE
Maintainer: Pelach Andras <pelach@github.com>
Homepage: https://github.com/pelach/g-flow
Depends: python3, python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1
Recommends: wireplumber, bluez, network-manager, wl-clipboard, python3-nautilus, python3-pil, poppler-utils, tesseract-ocr, python3-opencv, zbar-tools, qrencode
Description: Visual IF-THEN desktop automation for GNOME & Libadwaita
 Event-driven desktop automation rules (When -> Then) with conditional
 validity gates (Valid When) for GNOME, featuring a GTK4/Libadwaita UI,
 background systemd user daemon, GNOME Shell bridge, Overview search provider,
 Nautilus integration, and CLI control.
EOF

# DEBIAN/postinst: ikon/desktop cache frissítése és systemd user unit globális engedélyezése
cat > "$PKG_DIR/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -e

if [ "$1" = "configure" ]; then
    update-desktop-database /usr/share/applications 2>/dev/null || true
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor 2>/dev/null || true

    # Minden felhasználó munkamenetében engedélyezi a háttérdémont
    systemctl --global enable g-flow-daemon.service 2>/dev/null || true

    # Ha SUDO_USER alatt fut a telepítés, azonnal újraindítja/elindítja az aktív démonát
    if [ -n "$SUDO_USER" ] && [ "$SUDO_USER" != "root" ]; then
        USER_ID=$(id -u "$SUDO_USER" 2>/dev/null || true)
        if [ -n "$USER_ID" ] && [ -d "/run/user/$USER_ID" ]; then
            su - "$SUDO_USER" -c "XDG_RUNTIME_DIR=/run/user/$USER_ID systemctl --user daemon-reload && XDG_RUNTIME_DIR=/run/user/$USER_ID systemctl --user restart g-flow-daemon.service" 2>/dev/null || true
        fi
    fi
fi
EOF
chmod 0755 "$PKG_DIR/DEBIAN/postinst"

# DEBIAN/prerm: szolgáltatás kikapcsolása csomag eltávolításakor
cat > "$PKG_DIR/DEBIAN/prerm" <<'EOF'
#!/usr/bin/env bash
set -e

if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if [ -n "$SUDO_USER" ] && [ "$SUDO_USER" != "root" ]; then
        USER_ID=$(id -u "$SUDO_USER" 2>/dev/null || true)
        if [ -n "$USER_ID" ] && [ -d "/run/user/$USER_ID" ]; then
            su - "$SUDO_USER" -c "XDG_RUNTIME_DIR=/run/user/$USER_ID systemctl --user stop g-flow-daemon.service" 2>/dev/null || true
        fi
    fi
    systemctl --global disable g-flow-daemon.service 2>/dev/null || true
fi
EOF
chmod 0755 "$PKG_DIR/DEBIAN/prerm"

# DEBIAN/postrm: gyorsítótárak takarítása eltávolítás után
cat > "$PKG_DIR/DEBIAN/postrm" <<'EOF'
#!/usr/bin/env bash
set -e

if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    update-desktop-database /usr/share/applications 2>/dev/null || true
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor 2>/dev/null || true
fi
EOF
chmod 0755 "$PKG_DIR/DEBIAN/postrm"

# .deb csomag legyártása root:root tulajdonjoggal
dpkg-deb --build --root-owner-group "$PKG_DIR"

echo ""
echo ".deb package ready: $BUILD_ROOT/${PKG_NAME}_${VERSION}_${ARCH}.deb"
echo "Testing installation: sudo apt install ./build/${PKG_NAME}_${VERSION}_${ARCH}.deb"