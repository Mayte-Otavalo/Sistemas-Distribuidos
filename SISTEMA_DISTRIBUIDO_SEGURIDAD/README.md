# SISTEMA DISTRIBUIDO CON SEGURIDAD (CALIDAD DEL AIRE - 4 CLIENTES POR ESTACIÓN)

Este directorio contiene **los archivos esenciales** para la operación en producción del sistema distribuido de aprendizaje federado con **4 clientes divididos por estaciones climáticas** y su sistema de seguridad integral (cifrado Fernet, delimitación de tramas TCP y validación de esquemas).

---

## 1. División del Dataset por Estaciones (4 Clientes)

El dataset completo de calidad del aire (9,357 registros horarios) se divide de acuerdo con las **4 estaciones del año**, asignando una estación a cada cliente federado (70% entrenamiento local, 15% validación local/global y 15% prueba global):

| Cliente | Estación Climática | Meses Incluidos | Entrenamiento (`non_iid_train.csv`) | Validación Local (`local_val.csv`) | Clave Fernet |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **`client_1`** | **Primavera** | Marzo, Abril, Mayo (3, 4, 5) | 1,963 muestras | 420 muestras | `client/.client_1.key` |
| **`client_2`** | **Verano** | Junio, Julio, Agosto (6, 7, 8) | 1,545 muestras | 331 muestras | `client/.client_2.key` |
| **`client_3`** | **Otoño** | Septiembre, Octubre, Noviembre (9, 10, 11) | 1,528 muestras | 327 muestras | `client/.client_3.key` |
| **`client_4`** | **Invierno** | Diciembre, Enero, Febrero (12, 1, 2) | 1,512 muestras | 324 muestras | `client/.client_4.key` |

- **Validación Global (`server/global_val.csv`)**: 1,402 muestras estratificadas de las 4 estaciones.
- **Prueba Global (`server/global_test.csv`)**: 1,407 muestras estratificadas de las 4 estaciones.
- También se incluye `iid_train.csv` (1,637 muestras por cliente) para pruebas comparativas con distribución aleatoria uniforme.

Para regenerar las particiones por estación en cualquier momento:
```bash
python data_prep.py
```

---

## 2. Estructura de Archivos Esenciales

```text
SISTEMA_DISTRIBUIDO_SEGURIDAD/
├── client/                               # Módulo del Cliente Federado (Nodos 1, 2, 3 y 4)
│   ├── .client_1.key                     # Clave simétrica Fernet privada de Cliente 1 (Primavera)
│   ├── .client_2.key                     # Clave simétrica Fernet privada de Cliente 2 (Verano)
│   ├── .client_3.key                     # Clave simétrica Fernet privada de Cliente 3 (Otoño)
│   ├── .client_4.key                     # Clave simétrica Fernet privada de Cliente 4 (Invierno)
│   ├── client.py                         # Proceso principal de ejecución de clientes federados
│   ├── communication.py                  # Comunicación TCP cliente, framing y cifrado
│   ├── data_loader.py                    # Carga y aislamiento de particiones de datos por estación
│   ├── encryption.py                     # Gestor de seguridad y cifrado Fernet del cliente
│   ├── local_training.py                 # Ciclo de entrenamiento local (PyTorch) y cálculo de deltas
│   └── local_data/                       # Particiones locales de datos privados por estación
│       ├── client_1/                     # Datos privados de Cliente 1 - Primavera (non_iid, iid, val)
│       ├── client_2/                     # Datos privados de Cliente 2 - Verano (non_iid, iid, val)
│       ├── client_3/                     # Datos privados de Cliente 3 - Otoño (non_iid, iid, val)
│       └── client_4/                     # Datos privados de Cliente 4 - Invierno (non_iid, iid, val)
├── server/                               # Módulo del Servidor Coordinador (Nodo 0)
│   ├── aggregation.py                    # Algoritmo de agregación federada FedAvg
│   ├── communication.py                  # Servidor TCP concurrente, recepción de tramas y descifrado
│   ├── encryption.py                     # Gestor de claves y cifrado Fernet para los 4 clientes
│   ├── evaluation.py                     # Evaluación del modelo global sobre conjuntos no vistos
│   ├── fault_tolerance.py                # Tolerancia a fallos, persistencia, idempotencia y logs
│   ├── global_model.py                   # Definición de la red neuronal MLP (PyTorch)
│   ├── global_test.csv                   # Conjunto de prueba global estratificado por estaciones
│   ├── global_val.csv                    # Conjunto de validación global estratificado por estaciones
│   ├── server.py                         # Proceso principal del Servidor Coordinador (min_clients=4)
│   ├── checkpoints/                      # Almacén de checkpoints atómicos de rondas
│   └── logs/                             # Registro estructurado de eventos y fallos
├── schemas/                              # Validación formal de mensajería (client_1 a client_4)
│   ├── message.xsd                       # Esquema XSD para validar mensajes XML
│   ├── request.schema.json               # Esquema JSON Schema para peticiones cliente
│   └── response.schema.json              # Esquema JSON Schema para respuestas del servidor
├── data_prep.py                          # Script de partición del dataset por estaciones para 4 clientes
├── protocol.py                           # Delimitación de tramas TCP (4 bytes header), serialización y esquemas
├── requirements.txt                      # Dependencias exactas requeridas de Python
├── test_comm_and_security.py             # Script de verificación de red, esquemas y cifrado (4 clientes)
├── run_demo_local.py                     # Demostración local integral (servidor + 4 clientes en 1 solo comando)
└── README.md                             # Esta guía de uso y despliegue
```

---

## 3. Componentes de Seguridad Implementados

1. **Cifrado Simétrico Autenticado (Fernet / AES-128-CBC + HMAC-SHA256)**:
   - Cada uno de los 4 clientes dispone de una clave secreta independiente (`.client_1.key` a `.client_4.key`).
   - El servidor mantiene el almacén de claves en `server/encryption.py` asociadas por ID de cliente.
   - Todo el tráfico de pesos, deltas y reportes viaja encriptado y autenticado.
2. **Delimitación de Tramas (Message Framing en `protocol.py`)**:
   - Encabezado binario de 4 bytes (`>I`) que previene la fragmentación o solapamiento en el buffer TCP.
3. **Validación Estricta de Integridad y Esquemas**:
   - Validación con **JSON Schema** (`request.schema.json`, `response.schema.json`).
   - Validación con **XML XSD** (`message.xsd`).
   - Validación semántica programática en `protocol.py` para `client_1`, `client_2`, `client_3` y `client_4`.
4. **Idempotencia y Tolerancia a Fallos (`server/fault_tolerance.py`)**:
   - Cada mensaje incluye un identificador único (UUID). Mensajes retransmitidos o duplicados son descartados automáticamente.
   - Si alguno de los 4 clientes sufre una caída tras el timeout, el servidor activa la agregación parcial tolerante a fallos y guarda checkpoints atómicos.

---

## 4. Instrucciones de Ejecución con Seguridad Activada

### 4.1. Verificación Inicial de Seguridad y Comunicación (4 Clientes)
```bash
python test_comm_and_security.py
```

### 4.2. Demostración Todo en Uno en Local (Servidor + 4 Clientes por Estación con 1 solo comando)
```bash
# Ejecutar 2 rondas con los 4 clientes entrenando sobre sus estaciones con cifrado Fernet activo
python run_demo_local.py --rounds 2

# Ejecutar 5 rondas completas
python run_demo_local.py --rounds 5
```

### 4.3. Despliegue Manual o en Red (Servidor + 4 Clientes)

**Servidor Coordinador (esperando 4 clientes):**
```bash
python server/server.py --host 0.0.0.0 --port 5000 --rounds 5 --min-clients 4 --encryption
```

**Cliente 1 (Primavera: Marzo - Mayo):**
```bash
python client/client.py --client-id client_1 --server-host <IP_DEL_SERVIDOR> --server-port 5000 --distribution non_iid --rounds 5 --encryption
```

**Cliente 2 (Verano: Junio - Agosto):**
```bash
python client/client.py --client-id client_2 --server-host <IP_DEL_SERVIDOR> --server-port 5000 --distribution non_iid --rounds 5 --encryption
```

**Cliente 3 (Otoño: Septiembre - Noviembre):**
```bash
python client/client.py --client-id client_3 --server-host <IP_DEL_SERVIDOR> --server-port 5000 --distribution non_iid --rounds 5 --encryption
```

**Cliente 4 (Invierno: Diciembre - Febrero):**
```bash
python client/client.py --client-id client_4 --server-host <IP_DEL_SERVIDOR> --server-port 5000 --distribution non_iid --rounds 5 --encryption
```

---

## 5. Despliegue en Raspberry Pi con Docker

El proyecto incluye `Dockerfile`, `.dockerignore` y `docker-compose.yml` optimizados para arquitecturas **ARM64** (Raspberry Pi 3/4/5 con Raspberry Pi OS de 64 bits) y **AMD64** (PC/Laptop), instalando PyTorch en versión CPU para reducir el tamaño de la imagen y el consumo de RAM.

### 5.1. Instalar Docker en cada Raspberry Pi
En la terminal de cada Raspberry Pi:
```bash
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER
newgrp docker
```

### 5.2. Construir la Imagen Docker
Copia la carpeta `SISTEMA_DISTRIBUIDO_SEGURIDAD` en cada nodo (PC/Raspberry Pi) y construye la imagen:
```bash
docker build -t air-quality-federated:latest .
```

### 5.3. Opción A: Ejecución Distribuida en Red Local (Varias Raspberry Pi Físicas)

Supongamos que el **Servidor Coordinador** corre en la IP `192.168.1.100` (puede ser una PC o una Raspberry Pi) y cada **Cliente** corre en su propia Raspberry Pi conectada a la misma red LAN/Wi-Fi:

1. **En el Nodo Servidor (`192.168.1.100`):**
   ```bash
   docker run --rm -it -p 5000:5000 \
     -v "$(pwd)/server/checkpoints:/app/server/checkpoints" \
     -v "$(pwd)/server/logs:/app/server/logs" \
     air-quality-federated:latest \
     python server/server.py --host 0.0.0.0 --port 5000 --rounds 5 --min-clients 4 --timeout 60 --encryption
   ```

2. **En la Raspberry Pi 1 (Primavera - `client_1`):**
   ```bash
   docker run --rm -it air-quality-federated:latest \
     python client/client.py --client-id client_1 --server-host 192.168.1.100 --server-port 5000 --distribution non_iid --rounds 5 --encryption
   ```

3. **En la Raspberry Pi 2 (Verano - `client_2`):**
   ```bash
   docker run --rm -it air-quality-federated:latest \
     python client/client.py --client-id client_2 --server-host 192.168.1.100 --server-port 5000 --distribution non_iid --rounds 5 --encryption
   ```

4. **En la Raspberry Pi 3 (Otoño - `client_3`):**
   ```bash
   docker run --rm -it air-quality-federated:latest \
     python client/client.py --client-id client_3 --server-host 192.168.1.100 --server-port 5000 --distribution non_iid --rounds 5 --encryption
   ```

5. **En la Raspberry Pi 4 (Invierno - `client_4`):**
   ```bash
   docker run --rm -it air-quality-federated:latest \
     python client/client.py --client-id client_4 --server-host 192.168.1.100 --server-port 5000 --distribution non_iid --rounds 5 --encryption
   ```

> **Nota:** Si tienes menos de 4 Raspberry Pi físicas, puedes cambiar `--min-clients` en el servidor o levantar más de un contenedor cliente en una misma Raspberry Pi.

### 5.4. Opción B: Levantar los 5 Contenedores con Docker Compose (Simulación de Clúster)

Para levantar el servidor y los 4 clientes en contenedores independientes conectados por una red virtual Docker en una sola máquina o Raspberry Pi:
```bash
docker compose up --build
```
También puedes personalizar parámetros mediante variables de entorno:
```bash
ROUNDS=5 FORMAT=xml DISTRIBUTION=non_iid docker compose up
```
