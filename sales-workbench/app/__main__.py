import threading
import webbrowser
from typing import Optional

from . import create_app
from .db import init_db


HOST = "127.0.0.1"
PORT = 5123
LOCAL_URL = f"http://{HOST}:{PORT}/"


def build_app(config: Optional[dict] = None):
    app = create_app(config)
    with app.app_context():
        init_db()
    return app


def main() -> None:
    app = build_app()
    opener = threading.Timer(0.8, webbrowser.open, args=(LOCAL_URL,))
    opener.daemon = True
    opener.start()
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
