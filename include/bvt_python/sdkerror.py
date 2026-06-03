from . import error

class SDKError(Exception):
    def __init__(self, return_code):
        self.return_code = return_code
        self.error_name = error.Error.get_name(return_code)
        self.error_message = error.Error.get_string(return_code)

    def __str__(self):
        error_name = self.error_name.decode('utf-8', errors='replace') if isinstance(self.error_name, bytes) else str(self.error_name)
        error_message = self.error_message.decode('utf-8', errors='replace') if isinstance(self.error_message, bytes) else str(self.error_message)
        return "BlueView.SDKError: " + str(self.return_code) + " : " + error_name + " : " + error_message
