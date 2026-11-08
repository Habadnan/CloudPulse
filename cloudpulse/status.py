def classify(ping, dns, interrupted=False):
    if interrupted:
        return 'interrupted'
    if ping['status'] in ('error', 'unreachable') or dns['status'] == 'error':
        return 'error'
    if (ping['packet_loss_percent'] or 0) > 0 or (ping['latency_ms'] or 0) > 100 or (dns['resolution_ms'] or 0) > 250:
        return 'degraded'
    return 'healthy'
