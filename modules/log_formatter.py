import logging

class CustomFormatter(logging.Formatter):
    grey = "\x1b[38;20m"
    yellow = "\x1b[33;20m"
    red = "\x1b[31;20m"
    bold_red = "\x1b[31;1m"
    blue_bg = "\x1b[48:5:4m"
    reset_bg = "\x1b[49m"
    reset = "\x1b[0m"
    format = "[%(levelname)s] {}%(name)s@%(filename)s:%(lineno)s{} - %(message)s".format(blue_bg, reset_bg)

    FORMATS = {
        logging.DEBUG: grey + format + reset,
        logging.INFO: grey + format + reset,
        logging.WARNING: yellow + format + reset,
        logging.ERROR: red + format + reset,
        logging.CRITICAL: bold_red + format + reset
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt)
        return formatter.format(record)
    
def get_default_stream_handler() -> logging.StreamHandler:

    # Filter so external Python modules do not output logs
    class NoLibraryFilter(logging.Filter):
        def filter(self, record):
            # Exclude logs by matplotlib, PIL, etc
            return record.name.startswith(('modules', 'root', 'werkzeug')) or record.name == "tema.main" or record.name == "uavnavigation.main"
    
    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.addFilter(NoLibraryFilter())
    ch.setFormatter(CustomFormatter())
    return ch