// GNOME does not say which window is in front, except to its extensions.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class Atdesk extends Extension {
    // GNOME calls this at login and after unlocking, and disable() when the screen locks
    enable() {
        this._socket = Gio.Socket.new(Gio.SocketFamily.UNIX, Gio.SocketType.DATAGRAM, Gio.SocketProtocol.DEFAULT);
        this._socket.set_blocking(false);
        this._address = Gio.UnixSocketAddress.new(GLib.build_filenamev([GLib.get_user_runtime_dir(), 'atdesk.sock']));
        global.display.connectObject('notify::focus-window', () => this._watch(), this);
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_LOW, 10, () => {
            this._tell();
            return GLib.SOURCE_CONTINUE;
        });
        this._watch();
    }

    disable() {
        global.display.disconnectObject(this);
        GLib.source_remove(this._timer);
        this._window?.disconnectObject(this);
        this._window = null;
        this._send({locked: true, idle: this._idle()});
        this._socket.close();
        this._socket = this._address = null;
    }

    _watch() {
        this._window?.disconnectObject(this);
        this._window = global.display.focus_window;
        this._window?.connectObject('notify::title', () => this._tell(), 'unmanaging', () => {
            this._window = null;
        }, this);
        this._tell();
    }

    _tell() {
        this._send({
            app: this._window?.get_wm_class() ?? '',
            title: this._window?.get_title() ?? '',
            window: this._window?.get_stable_sequence() ?? 0,
            idle: this._idle(),
        });
    }

    _idle() {
        return global.backend.get_core_idle_monitor().get_idletime() / 1000;
    }

    _send(message) {
        try {
            this._socket.send_to(this._address, new TextEncoder().encode(JSON.stringify(message)), null);
        } catch {
            // the recorder is not running: it will hear the next one
        }
    }
}
