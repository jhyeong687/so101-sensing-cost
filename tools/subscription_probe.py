"""Use the isolated subscription transport for a benchmark with its own response schema."""
import hashlib

from run_astra_study import Astra, write_json


def policy(directory, instructions, schema):
    agent = Astra(directory, 0)
    directory.joinpath("instructions.txt").write_text(instructions)
    schema_file = directory / "schema.json"
    write_json(schema_file, schema)
    agent.schema_sha256 = hashlib.sha256(schema_file.read_bytes()).hexdigest()
    return agent
