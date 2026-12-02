# from tema import main
#!/usr/bin/env python3
"""
Main entry point for the TEMA application.
This file imports and runs the Flask application from the tema package.
"""

from tema.main import run_app
import logging
from modules.log_formatter import get_default_stream_handler

# Configure logging
logging.basicConfig(encoding="utf-8", level=logging.DEBUG, handlers=[get_default_stream_handler()])
logger = logging.getLogger(__name__)

if __name__ == '__main__':
    try:
        logger.info("Starting TEMA application from root entry point...")
        app = run_app()
        logger.info("Flask application starting on port 8080...")
        app.run(port=8080, host="0.0.0.0", threaded=True)
    except KeyboardInterrupt:
        logger.info("Received interrupt signal, shutting down...")
    except Exception as e:
        logger.error(f"Application failed to start: {e}")
