from http.client import HTTPException

from app.intake.desk_link import request_json


class PeerUnavailable(Exception):
    """The opposite desk could not be reached or did not answer with JSON."""


def peer_request(peer, method, path, body=None):
    if peer is None:
        raise PeerUnavailable('no peer desk is configured')
    try:
        return request_json(peer, method, path, body, timeout=5)
    except (OSError, HTTPException):
        raise PeerUnavailable('peer desk is unavailable') from None


def peer_json(peer, method, path, body=None):
    status, reply = peer_request(peer, method, path, body)
    if not isinstance(reply, dict):
        raise PeerUnavailable('peer desk returned a non-object body')
    return status, reply
