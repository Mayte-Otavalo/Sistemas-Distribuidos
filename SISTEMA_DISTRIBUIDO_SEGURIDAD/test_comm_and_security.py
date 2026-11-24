"""
Script de verificación para Fase 2 (TCP sockets), Fase 3 (JSON y XML) y Fase 4 (Cifrado Fernet).
"""

import time
import threading
from client.encryption import ClientSecurityManager
from server.encryption import ServerSecurityManager
from server.communication import ServerCommunication
from client.communication import ClientCommunication

def run_tests():
    print("=" * 60)
    print("INICIANDO PRUEBAS DE COMUNICACIÓN, ESQUEMAS Y SEGURIDAD")
    print("=" * 60)

    # 1. Configurar claves Fernet independientes para los 4 clientes
    client_ids = ["client_1", "client_2", "client_3", "client_4"]
    client_secs = {cid: ClientSecurityManager(cid) for cid in client_ids}

    srv_sec = ServerSecurityManager()
    for cid, c_sec in client_secs.items():
        srv_sec.register_client_key(cid, c_sec.get_key())

    # Handler del servidor para solicitudes
    def mock_server_handler(req_data, client_addr):
        service = req_data.get("service")
        round_num = req_data.get("round", 0)
        cid = req_data.get("client_id", "unknown")

        if service == "get_global_model":
            return {
                "status": "success",
                "round": round_num,
                "model_version": round_num,
                "message": "Global model delivered",
                "client_id": cid
            }
        elif service == "training_report":
            return {
                "status": "received",
                "round": round_num,
                "message": f"Reporte de {cid} registrado",
                "client_id": cid
            }
        else:
            return {"status": "error", "round": round_num, "message": "Servicio desconocido"}

    # -------------------------------------------------------------
    # PRUEBA A: Servidor en texto claro (JSON y XML)
    # -------------------------------------------------------------
    print("\n--- PRUEBA A: Comunicación en texto claro (JSON y XML) ---")
    server_plain = ServerCommunication(host="127.0.0.1", port=5555, use_encryption=False)
    server_plain.start(mock_server_handler)
    time.sleep(0.5)

    client1_plain = ClientCommunication(server_host="127.0.0.1", server_port=5555, client_id="client_1", use_encryption=False)
    client2_plain = ClientCommunication(server_host="127.0.0.1", server_port=5555, client_id="client_2", use_encryption=False)
    client3_plain = ClientCommunication(server_host="127.0.0.1", server_port=5555, client_id="client_3", use_encryption=False)
    client4_plain = ClientCommunication(server_host="127.0.0.1", server_port=5555, client_id="client_4", use_encryption=False)

    # 1. Cliente 1 solicita modelo en JSON (validado por JSON Schema)
    req_json = {"client_id": "client_1", "service": "get_global_model", "round": 1, "format": "json"}
    resp1, m1 = client1_plain.send_request(req_json, format_type="json")
    print(f"[Cliente 1 JSON]: Status={resp1.get('status')} | RTT={m1['round_trip_time_ms']:.2f}ms | Bytes={m1['bytes_sent']}")
    assert resp1["status"] == "success", "Fallo en solicitud JSON Cliente 1"

    # 2. Cliente 2 solicita modelo en XML (validado por XSD)
    req_xml = {"client_id": "client_2", "service": "get_global_model", "round": 1, "format": "xml"}
    resp2, m2 = client2_plain.send_request(req_xml, format_type="xml")
    print(f"[Cliente 2 XML]: Status={resp2.get('status')} | RTT={m2['round_trip_time_ms']:.2f}ms | Bytes={m2['bytes_sent']}")
    assert resp2["status"] == "success", "Fallo en solicitud XML Cliente 2"

    # 3. Clientes 3 y 4 solicitan modelo en JSON y XML
    req_c3 = {"client_id": "client_3", "service": "get_global_model", "round": 1, "format": "json"}
    resp3_m, _ = client3_plain.send_request(req_c3, format_type="json")
    assert resp3_m["status"] == "success", "Fallo en solicitud JSON Cliente 3"

    req_c4 = {"client_id": "client_4", "service": "get_global_model", "round": 1, "format": "xml"}
    resp4_m, _ = client4_plain.send_request(req_c4, format_type="xml")
    assert resp4_m["status"] == "success", "Fallo en solicitud XML Cliente 4"

    # 4. Reporte de entrenamiento (validación programática en código)
    req_rep = {"client_id": "client_3", "service": "training_report", "round": 1, "samples": 1528, "local_loss": 0.045}
    resp3, _ = client3_plain.send_request(req_rep, format_type="json")
    print(f"[Reporte de entrenamiento válido (client_3)]: Status={resp3.get('status')} | Msg={resp3.get('message')}")
    assert resp3["status"] == "received", "Fallo en training_report"

    # 5. Reporte inválido (samples negativo o tipo incorrecto)
    req_rep_bad = {"client_id": "client_1", "service": "training_report", "round": 1, "samples": -10, "local_loss": 0.045}
    resp_bad, _ = client1_plain.send_request(req_rep_bad, format_type="json")
    print(f"[Reporte inválido rechazado]: Status={resp_bad.get('status')} | Msg={resp_bad.get('message')}")
    assert resp_bad["status"] == "error", "Servidor no rechazó reporte inválido"

    client1_plain.close()
    client2_plain.close()
    client3_plain.close()
    client4_plain.close()
    server_plain.stop()
    time.sleep(0.5)

    # -------------------------------------------------------------
    # PRUEBA B: Servidor con cifrado simétrico Fernet (4 Clientes)
    # -------------------------------------------------------------
    print("\n--- PRUEBA B: Comunicación Cifrada con Fernet (4 Clientes) ---")
    server_enc = ServerCommunication(
        host="127.0.0.1", port=5556,
        security_manager=srv_sec, use_encryption=True
    )
    server_enc.start(mock_server_handler)
    time.sleep(0.5)

    for idx, cid in enumerate(client_ids, start=1):
        fmt = "json" if idx % 2 == 1 else "xml"
        c_enc = ClientCommunication(
            server_host="127.0.0.1", server_port=5556,
            client_id=cid, security_manager=client_secs[cid], use_encryption=True
        )
        req_msg = {"client_id": cid, "service": "get_global_model", "round": 1, "format": fmt}
        resp_enc, m_enc = c_enc.send_request(req_msg, format_type=fmt)
        print(f"[{cid} Cifrado {fmt.upper()}]: Status={resp_enc.get('status')} | EncTime={m_enc['encryption_time_ms']:.3f}ms | Bytes={m_enc['bytes_sent']}")
        assert resp_enc["status"] == "success", f"Fallo en cifrado {cid}"
        if cid == "client_1":
            assert m_enc['bytes_sent'] > m1['bytes_sent'], "El payload cifrado debe incluir overhead de Fernet"
        c_enc.close()

    server_enc.stop()

    print("\n" + "=" * 60)
    print("TODAS LAS PRUEBAS DE FASE 2, 3 Y 4 PASARON SATISFACTORIAMENTE")
    print("=" * 60)

if __name__ == "__main__":
    run_tests()
