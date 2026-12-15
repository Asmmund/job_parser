import pytest
from src.agent import JobAgent

def t_test_parse_resume_not_found():
    agent = JobAgent()
    with pytest.raises(FileNotFoundError):
        agent.parse_resume("nonexistent.pdf")

def test_match_vacancy():
    agent = JobAgent()
    skills = ["Python", "API"]
    vacancy_match = {"requirements": "Looking for Python and REST API developer"}
    vacancy_nomatch = {"requirements": "Looking for Java developer"}
    
    assert agent.match_vacancy(vacancy_match, skills) is True
    assert agent.match_vacancy(vacancy_nomatch, skills) is False

def test_generate_cover_letter():
    agent = JobAgent()
    letter = agent.generate_cover_letter("Senior Python Developer", ["Python", "API"])
    assert "Senior Python Developer" in letter
    assert "Anton Ermolenko" in letter
    assert "Python" in letter
