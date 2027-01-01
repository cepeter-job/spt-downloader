"""Synthetic worker stdin for CLI mode tests."""
import json
import threading


class StartInput:
    def __init__(self, job):
        self.job = job
        self.first = True
        self.release = threading.Event()

    def readline(self, limit):
        if self.first:
            self.first = False
            return json.dumps({'job_id': self.job, 'command': 'start'}) + '\n'
        self.release.wait(10)
        return ''
