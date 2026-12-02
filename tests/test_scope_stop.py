"""Stopping the Qt Scope View must not re-arm the scope with an empty channel list (device error 0x14)."""

from unittest.mock import MagicMock


def test_request_without_channels_is_not_sent(qt_app):
    """AppState.request_scope_data() sends nothing when no scope channel is configured."""
    from pyx2cscope.gui.qt.models.app_state import AppState

    state = AppState()
    scope = MagicMock()
    scope.scope_setup.list_channels.return_value = {}
    state._x2cscope = scope
    state.request_scope_data()
    scope.request_scope_data.assert_not_called()
    scope.scope_setup.list_channels.return_value = {"a": object()}
    state.request_scope_data()
    scope.request_scope_data.assert_called_once()


def test_stop_disables_polling_before_clearing(qt_app):
    """Stop: the poller is switched off before the channels are cleared under the AppState lock."""
    from pyx2cscope.gui.qt.tabs.scope_view_tab import ScopeViewTab

    order = []
    state = MagicMock()
    state.stop_scope.side_effect = lambda: order.append("clear")
    tab = ScopeViewTab(state)
    tab.scope_sampling_changed.connect(lambda on, _single: order.append(f"polling {on}"))
    tab._sampling_active = True
    tab._stop_sampling()
    assert order == ["polling False", "clear"]


def test_poller_does_not_rearm_after_stop(qt_app):
    """If sampling stops while the poller reads a capture, it does not request the next one."""
    from pyx2cscope.gui.qt.workers.data_poller import DataPoller

    state = MagicMock()
    state.is_connected.return_value = True
    state.is_scope_data_ready.return_value = True
    poller = DataPoller(state)
    poller.set_scope_polling_enabled(True, single_shot=False)

    def read_and_stop():
        poller.set_scope_polling_enabled(False)   # the user pressed Stop meanwhile
        return {"a": [1.0]}

    state.get_scope_channel_data.side_effect = read_and_stop
    poller._poll_scope_data()
    state.request_scope_data.assert_not_called()
