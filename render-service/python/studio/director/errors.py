# What the director says when it will not (or cannot) make a video: a code for the caller, a message it can show the owner,
# and the details (which photo, which fields, which engine problems).
class DirectorRefusal(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self):
        return {"status": "refused", "code": self.code, "message": self.message, **self.details}
