"""Which way a request reached this machine's console (R16742, R16741; shared by R16611-13 and R16611-14). It grants
nothing: who the caller is comes from the token alone (callers.identify). The way in only limits: a join request needs
a Cooperate code unless it came over the tailnet, an owner's token is not for the public address, and this computer's
own token is handed only to a page opened at this computer (callers.may_hand_over).

  'local'    this machine itself: a loopback peer, a loopback Host, no proxy header
  'tailnet'  Tailscale serve, from a device of the owner's Tailscale network
  'public'   Tailscale Funnel, from the internet
  'other'    anything else (another proxy or tunnel, a direct call from another machine, a Host that is not this
             computer's, as in DNS rebinding): treat it as 'public'

Why Tailscale's headers can be believed (read in tailscale v1.106.4 ipn/ipnlocal/serve.go, the version installed when
this was written; the same on main): reverseProxy.ServeHTTP rewrites every proxied request. addTailscaleIdentityHeaders
first deletes what the client sent of Tailscale-User-Login, -User-Name, -User-Profile-Pic, -Funnel-Request and
-Headers-Info (also spelled with `_`), then sets `Tailscale-Funnel-Request: ?1` on every Funnel request;
addProxyForwardedHeaders replaces X-Forwarded-For with the one address the connection came from. Tailscale-User-Login
is missing for tagged devices, so the address decides, not the login.
"""
import ipaddress

ROUTES = ('local', 'tailnet', 'public', 'other')
TRUSTED = ('local', 'tailnet')      # where a join request needs no code, and an owner's token works
# A tunnel (Tailscale Funnel / serve, cloudflared) or reverse proxy adds one of these; any of them = not local
PROXY_NAMES = {'forwarded', 'x-real-ip', 'true-client-ip',
               'x-ab-member'}       # R9179: a member's runner names itself remote
PROXY_PREFIXES = ('x-forwarded-', 'tailscale-', 'cf-')
SERVE_NAMES = {'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto'}      # what Tailscale itself sets of them
TAILNET = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))


def is_loopback(peer):
    peer = str(peer or '')
    return peer.startswith('127.') or peer in ('::1', '::ffff:127.0.0.1')


def is_loopback_host(host):
    """A `Host` header that names this computer: localhost, 127.x.x.x or [::1], with or without a port."""
    host = (host or '').strip().lower()
    name = host if host.endswith(']') else host.rsplit(':', 1)[0]
    if name in ('localhost', '[::1]'):
        return True
    try:
        return ipaddress.IPv4Address(name).is_loopback
    except ValueError:
        return False


def tailnet_addr(headers):
    """-> the tailnet address Tailscale serve says the request came from, or None."""
    got = headers.get_all('X-Forwarded-For') or []
    if len(got) != 1:
        return None
    try:
        a = ipaddress.ip_address(got[0].strip())      # a list ("a, b") is another proxy's: no address
    except ValueError:
        return None
    return str(a) if any(a in net for net in TAILNET) else None


def way_in(headers, peer):
    """-> one of ROUTES (see above). `headers`: the request's message object; `peer`: the address of the connection."""
    if not is_loopback(peer):
        return 'other'
    names = {k.lower() for k in headers.keys()}
    marks = {n for n in names if n in PROXY_NAMES or n.startswith(PROXY_PREFIXES)}
    if not marks:
        return 'local' if is_loopback_host(headers.get('Host')) else 'other'
    if 'tailscale-funnel-request' in names:
        return 'public'
    if any(n not in SERVE_NAMES and not n.startswith('tailscale-') for n in marks) or not tailnet_addr(headers):
        return 'other'
    return 'tailnet'


def forwarded(value):
    """The board service's reading of the console's X-AB-Forwarded: none = a caller at this computer; a word it does
    not know (an older console's 'remote') = 'other'."""
    if value is None:
        return 'local'
    value = value.strip().lower()
    return value if value in ROUTES else 'other'
