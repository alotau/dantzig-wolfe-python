"""Focused unit tests for the dwsolver command-line interface."""

from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from dwsolver.cli import main


def test_decomposition_report_rejects_output_collision_before_solve_or_write(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "model.lp"
    output_path = tmp_path / "model.decomposition.json"

    with (
        patch("dwsolver.cli.Problem.from_standard_lp") as parse_standard_lp,
        patch("dwsolver.cli.solve") as solve,
        patch("pathlib.Path.write_text") as write_text,
    ):
        result = CliRunner().invoke(
            main,
            [
                "--decomposition-report",
                "--output",
                str(output_path),
                str(input_path),
            ],
        )

    assert result.exit_code == 1
    assert "must use different paths" in result.stderr
    parse_standard_lp.assert_not_called()
    solve.assert_not_called()
    write_text.assert_not_called()
