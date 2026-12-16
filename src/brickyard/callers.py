"""Who is calling (R16741, R16611-14): the token says who and with what role (members.identify); where the request
came from gives nobody anything. The way in (reqroute.way_in) is used for two things only:

- an owner's token works at this computer and over the owner's tailnet, nowhere else (identify; R16611-9);
- this computer's own token is handed only to a page opened at this computer (may_hand_over; R16611-11).
"""
from . import members, reqroute

OWNER_REFUSED = ("the owner's token works at this computer and inside the owner's Tailscale network only, not over "
                 "the public address")


def refuse_owner_route(token, route):
    """MemberError 403 for an owner's token that came another way than reqroute.TRUSTED: before it is looked up, so
    the answer says nothing about the token and no use is recorded."""
    if (token or '').startswith(members.OWNER_PREFIX) and route not in reqroute.TRUSTED:
        raise members.MemberError(OWNER_REFUSED, 403)


def identify(fdirs, token, route):
    """-> members.identify's {person, device, role, id, local} of `token` in the first of `fdirs` (an iterable of
    family dirs) that knows it. MemberError 401: no token or not a usable one; 403: refuse_owner_route."""
    if not token:
        raise members.MemberError('this needs a token (Authorization: Bearer <token>)', 401)
    refuse_owner_route(token, route)
    for d in fdirs:
        who = members.identify(d, token)
        if who:
            return who
    raise members.MemberError('not a member of that board (unknown, expired or revoked token)', 401)


def may_hand_over(headers, peer):
    """May this request be given this computer's own token? Only a page this console served to a browser at this
    computer: the 'local' way in, the console's own header (no other site can send it without a CORS preflight, which
    is never answered), and an Origin that is this very address (a browser puts it on every POST and no page can
    choose it). A name another site points at 127.0.0.1 (DNS rebinding) has that name as Host: not 'local'."""
    if reqroute.way_in(headers, peer) != 'local' or headers.get('X-AB-UI') != '1':
        return False
    if headers.get('Sec-Fetch-Site') not in (None, 'same-origin'):
        return False
    return (headers.get('Origin') or '').lower() == 'http://' + (headers.get('Host') or '').strip().lower()
