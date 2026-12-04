from __future__ import annotations

from pathlib import Path

from skillet.catalog import SkillCatalog
from skillet.kafka_sim import KafkaSimulator
from skillet.server import build_server

REPO = Path(__file__).resolve().parents[2]
SKILLS = REPO / "skills"
EVIL = REPO / "evil-skills"
FIXTURE = REPO / "fixtures" / "kafka-sim.json"


def good_server():
    return build_server(SkillCatalog.from_directory(SKILLS), kafka=KafkaSimulator.from_file(FIXTURE))
