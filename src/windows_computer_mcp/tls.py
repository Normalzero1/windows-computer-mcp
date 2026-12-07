"""Direct TLS keeps the real socket peer available for the live IP policy."""
import ssl
import time


def validate_certificate(settings, *, allow_expired=False):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(settings.tls_pem_file))
    info = ssl._ssl._test_decode_cert(str(settings.tls_pem_file))
    if ('DNS', settings.tls_hostname) not in info.get('subjectAltName', ()):
        raise ValueError('Certificate does not match the Tailscale hostname')
    if ssl.cert_time_to_seconds(info['notBefore']) > time.time():
        raise ValueError('Tailscale HTTPS certificate is not yet valid; check the system clock')
    if not allow_expired and ssl.cert_time_to_seconds(info['notAfter']) <= time.time():
        raise ValueError('Tailscale HTTPS certificate has expired; renew it')
    return info


def certificate_status(settings):
    if not settings.tls_hostname:
        return {'enabled': False}
    try:
        info = validate_certificate(settings)
        return {'enabled': True, 'valid': True, 'hostname': settings.tls_hostname,
                'expires': info['notAfter'],
                'days_remaining': max(0, int((ssl.cert_time_to_seconds(info['notAfter']) - time.time()) / 86400))}
    except (OSError, ValueError):
        return {'enabled': True, 'valid': False, 'hostname': settings.tls_hostname}
