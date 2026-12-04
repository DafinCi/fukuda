"""Application entry point for the Fukuda Stepping Test desktop application."""

import logging
from pathlib import Path
import sys
from types import TracebackType

# Ensure bundle/project root is importable when launched via `python app/main.py`.
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from PySide6.QtWidgets import QApplication

from app.config import load_config
from app.data.database import Database
from app.ui.main_window import MainWindow


def configure_logging(logs_dir: Path) -> logging.Logger:
    """Configure UTF-8 file logging into data/logs/app.log."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "app.log"

    logger = logging.getLogger("fukuda_fst")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    logger.addHandler(file_handler)
    return logger


def _run_event_loop(qapp: QApplication) -> int:
    return int(qapp.exec())


def main(*, start_camera: bool = True, show_window: bool = True) -> int:
    """Initialize config, logging, SQLite, and run the PySide6 MainWindow."""
    config = load_config()
    config.ensure_data_dirs()
    logger = configure_logging(config.logs_dir)
    logger.info("Memulai aplikasi Fukuda Stepping Test.")

    original_excepthook = sys.excepthook

    def _log_unhandled_exception(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        logger.critical(
            "Kesalahan tidak tertangani:",
            exc_info=(exc_type, exc_value, exc_tb),
        )
        original_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = _log_unhandled_exception

    db = Database(config.db_path)
    db.initialize()
    try:
        qapp = QApplication.instance()
        if qapp is None:
            qapp = QApplication(sys.argv)

        window = MainWindow(config=config, db=db, start_camera=start_camera)
        if show_window:
            window.show()
        exit_code = _run_event_loop(qapp)
        window.close()
        return exit_code
    finally:
        sys.excepthook = original_excepthook
        db.close()
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
