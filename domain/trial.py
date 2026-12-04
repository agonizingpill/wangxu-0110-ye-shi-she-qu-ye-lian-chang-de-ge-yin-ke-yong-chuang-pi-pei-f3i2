"""Compatibility entry point for the ranking trial (see :mod:`domain.experiment`).

The feature is implemented in ``domain.experiment``; this module re-exports its
public surface so callers and tests using the "trial" vocabulary can import the
same handlers.
"""
from domain.experiment import *  # noqa: F401,F403
from domain import experiment as _experiment

# Short aliases matching the trial vocabulary.
create_trial = _experiment.start
start_trial = _experiment.start
finish_trial = _experiment.stop
stop_trial = _experiment.stop
trial_report = _experiment.report
trial_status = _experiment.status
route_trial = _experiment.manage
assign_band = _experiment.context
