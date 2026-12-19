from mock import Mock


class Dialog(object):
    yesno = Mock(return_value=True)
    notification = Mock()
    ok = Mock()


class DialogProgress(object):
    create = Mock()
    update = Mock()
    close = Mock()
    iscanceled = Mock(return_value=False)
