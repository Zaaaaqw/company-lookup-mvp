from pathlib import Path
from typing import Optional

from flask import Flask


def create_app(config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(Path(app.root_path).parent / "data" / "workbench.db"),
    )
    if config:
        app.config.update(config)

    from .db import close_db

    app.teardown_appcontext(close_db)
    return app
