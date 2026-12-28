"""HTTP health check endpoint for the career.habr.com parser.

Used by CI/CD to verify the parser is functional before deployment.
Exposes /health on port 5001. Returns 200 when a live search returns
vacancies, 503 when degraded (no data), 500 on failure.
"""

from flask import Flask, jsonify

from career_habr_client import search

app = Flask(__name__)


@app.route("/health")
def health_check():
    try:
        vacancies = search("delivery manager", area=1, timeout=10)
        if len(vacancies) > 0:
            return jsonify({"status": "healthy", "parsed_count": len(vacancies)}), 200
        else:
            return jsonify({"status": "degraded", "message": "no data parsed"}), 503
    except Exception as exc:
        return jsonify({"status": "unhealthy", "error": str(exc)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001)
