"""La cola de escucha del servidor aguanta una rafaga de conexiones simultaneas.

Con el valor por omision de socketserver (5), una rafaga de 20 conexiones nuevas desborda la cola del kernel; el
reenvio de puertos de Docker Desktop corta esas conexiones sin respuesta («Remote end closed connection without
response»). Ver la falla P4 del ensayo con Postgres. No necesita Docker."""
import socket

import server


def test_cola_de_escucha_no_es_la_de_socketserver(monkeypatch):
    pedidos = []
    original = socket.socket.listen

    def espia(self, *a):
        pedidos.append(a[0] if a else None)
        return original(self, *a)

    monkeypatch.setattr(socket.socket, "listen", espia)
    httpd = server._BoundedServer(("127.0.0.1", 0), server.SyncHandler)
    try:
        assert server._BoundedServer.request_queue_size >= 64
        assert pedidos and pedidos[-1] >= 64, f"listen() recibio {pedidos}"
    finally:
        httpd.server_close()
