"""Deny outbound IP networking while a local processing action runs.

This is an application guard, not a security sandbox for untrusted Python or
checkpoints. Installation and explicitly invoked research tools run separately.
"""
from contextlib import contextmanager
import socket
from unittest.mock import patch


@contextmanager
def local_processing():
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_sendto = socket.socket.sendto

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError('OFFLINE_NETWORK_BLOCKED: local processing cannot connect to the network')
        return original_connect(sock, address)

    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError('OFFLINE_NETWORK_BLOCKED: local processing cannot connect to the network')
        return original_connect_ex(sock, address)

    def sendto(sock, *args):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError('OFFLINE_NETWORK_BLOCKED: local processing cannot send network datagrams')
        return original_sendto(sock, *args)

    def resolve(*args, **kwargs):
        raise OSError('OFFLINE_NETWORK_BLOCKED: local processing cannot resolve network hosts')

    with patch.object(socket.socket, 'connect', connect), \
            patch.object(socket.socket, 'connect_ex', connect_ex), \
            patch.object(socket.socket, 'sendto', sendto), \
            patch.object(socket, 'getaddrinfo', resolve):
        yield
