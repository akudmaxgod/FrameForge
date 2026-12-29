import argparse
import logging
import threading
import webbrowser
import sys
from pathlib import Path
from .db_backup import run_daily as copy_database_daily, trim_log
from .instance import AlreadyRunningError, InstanceLock
from .launch import open_running


def main():
    parser = argparse.ArgumentParser(description='Local Story Image Generator')
    parser.add_argument('--data', default=str(Path(__file__).resolve().parent.parent / 'data'))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='Open the local interface in a browser')
    args = parser.parse_args()
    root = Path(args.data)
    root.mkdir(parents=True, exist_ok=True)
    trim_log(root / 'app.log')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s',
                        handlers=[logging.StreamHandler(), logging.FileHandler(root / 'app.log', encoding='utf-8')])
    session_marker = root / 'active-session.marker'
    try:
        instance = InstanceLock(root / 'worker.lock')
    except AlreadyRunningError as error:
        return open_running(error, args.port, args.open)
    with instance:
        from .server import Application, make_server
        interrupted = session_marker.exists()
        session_marker.write_text('running', encoding='utf-8')
        app = Application(root)
        server = make_server(app, args.port)
        instance.record_port(server.server_port)
        app.worker.start(interrupted=interrupted)
        update_shutdown = threading.Event()
        try:
            updates = app.update_manager()
        except (OSError, ValueError):
            logging.warning('Could not initialize FrameForge update checks')
        else:
            threading.Thread(target=updates.run_daily, args=(update_shutdown,), daemon=True).start()
        from .frame_refine import refine_started
        from .old_look import redraw_started
        from .shared_portraits import borrow_started
        threading.Thread(target=borrow_started, args=(app.service,), daemon=True).start()
        threading.Thread(target=lambda: (redraw_started(app.service), refine_started(app.service)), daemon=True).start()
        threading.Thread(target=copy_database_daily, args=(root / 'app.sqlite', update_shutdown), daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'Image Generator: {url}', flush=True)
        if args.open:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        except Exception:
            logging.exception('Fatal server exception in serve_forever')
            raise
        finally:
            from .studio_processes import stop_children

            update_shutdown.set()
            stop_children()
            app.worker.stop()
            app.runtime.stop_all()
            server.server_close()
            session_marker.unlink(missing_ok=True)


if __name__ == '__main__':
    sys.exit(main())
