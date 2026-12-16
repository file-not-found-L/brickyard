"""Which way a request reached this machine's console (R16742, shared by R16611-13 and R16611-14). It grants nothing:
who the caller is comes from the token alone (members.identify). The way in only limits: a join request needs a
Cooperate code unless it came over the tailnet, and an owner's token is not for the public address.

  'local'    this machine itself: a loopback peer, a loopback Host, no proxy header
  'tailnet'  Tailscale serve, from a device of the owner's Tailscale network
  'public'   Tailscale Funnel, from the internet
  'other'    anything else (another proxy or tunnel, a direct call from another machine): treat it as 'public'

Why Tailscale's headers can be believed (tailscale ipn/ipnlocal/serve.go, addProxyForwardedHeaders and
addTailscaleIdentityHeaders, read 2026-12): its proxy deletes the Tailscale-* headers a client sent, sets
`Tailscale-Funnel-Request: ?1` itself on every Funnel request, and replaces X-Forwarded-For with the one address the
connection came from. Tailscale-User-Login is missing for tagged devices, so the address decides, not the login.
"""
import ipaddress

# A tunnel (Tailscale Funnel / serve, cloudflared) or reverse proxy adds one of these; any of them = not local
PROXY_HEADERS = ('X-Forwarded-For', 'X-Forwarded-Host', 'Forwarded', 'X-Real-IP', 'Tailscale-Funnel-Request',
                 'Tailscale-User-Login', 'CF-Connecting-IP',
                 'X-AB-Member')   # R9179: a member's runner names itself remote (it then needs its token)
FOREIGN_HEADERS = ('Forwarded', 'X-Real-IP', 'CF-Connecting-IP')    # Tailscale sets none of these
TAILNET = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))
TRUSTED = ('local', 'tailnet')      # where a join request needs no code and may become the owner's own device


def is_loopback(peer):
    peer = str(peer or '')
    return peer.startswith('127.') or peer in ('::1', '::ffff:127.0.0.1')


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


def way_in(headers, peer, host_ok):
    """-> 'local' | 'tailnet' | 'public' | 'other' (see above). `headers`: the request's message object; `peer`: the
    address of the connection; `host_ok`: its Host names this machine's loopback / the bound host."""
    if not is_loopback(peer):
        return 'other'
    if headers.get('Tailscale-Funnel-Request') is not None:
        return 'public'
    if not any(headers.get(h) is not None for h in PROXY_HEADERS):
        return 'local' if host_ok else 'other'
    if any(headers.get(h) is not None for h in FOREIGN_HEADERS) or not tailnet_addr(headers):
        return 'other'
    return 'tailnet'
