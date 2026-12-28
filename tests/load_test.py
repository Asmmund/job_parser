"""Locust load test for career.habr.com parser.

Runs the parser repeatedly and reports request/failure counts so CI can
fail when the error rate exceeds 1%.
"""

# Standard library imports
import time

# Third-party imports
from locust import HttpUser, between, task

# Local application imports
from src.career_habr_client import search


class ParserUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def parse_vacancies(self):
        start = time.monotonic()
        try:
            vacancies = search("delivery manager", area=1)
            if not vacancies:
                self.environment.events.request.fire(
                    request_type="PARSER",
                    name="parse_vacancies",
                    response_time=int((time.monotonic() - start) * 1000),
                    response_length=0,
                    exception=RuntimeError("no vacancies returned"),
                )
            else:
                self.environment.events.request.fire(
                    request_type="PARSER",
                    name="parse_vacancies",
                    response_time=int((time.monotonic() - start) * 1000),
                    response_length=len(vacancies),
                )
        except Exception as exc:
            self.environment.events.request.fire(
                request_type="PARSER",
                name="parse_vacancies",
                response_time=int((time.monotonic() - start) * 1000),
                response_length=0,
                exception=exc,
            )
