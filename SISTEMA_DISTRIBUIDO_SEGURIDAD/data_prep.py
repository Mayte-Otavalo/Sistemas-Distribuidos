"""
Script de preparación y partición de datos por ESTACIONES para 4 Clientes Federados
(AIR_QUALITY_DISTRIBUTED - SISTEMA_DISTRIBUIDO_SEGURIDAD).

Divide el dataset de calidad del aire en 4 clientes según las estaciones del año:
- client_1: Primavera (Marzo, Abril, Mayo)       -> Meses 3, 4, 5
- client_2: Verano    (Junio, Julio, Agosto)     -> Meses 6, 7, 8
- client_3: Otoño     (Septiembre, Octubre, Nov) -> Meses 9, 10, 11
- client_4: Invierno  (Diciembre, Enero, Feb)    -> Meses 12, 1, 2

Dentro de cada estación se reserva:
- 70% para entrenamiento local del cliente (non_iid_train.csv)
- 15% para validación local (local_val.csv) y validación global (server/global_val.csv)
- 15% para prueba global no vista (server/global_test.csv)
Además se genera una partición IID equitativa entre los 4 clientes (iid_train.csv).
"""

import os
import glob
import numpy as np
import pandas as pd

FEATURES_TARGET = [
    'CO(GT)', 'PT08.S1(CO)', 'NMHC(GT)', 'C6H6(GT)', 'PT08.S2(NMHC)',
    'NOx(GT)', 'PT08.S3(NOx)', 'NO2(GT)', 'PT08.S4(NO2)', 'PT08.S5(O3)',
    'T', 'RH', 'AH'
]

SEASON_CLIENTS = {
    "client_1": {"name": "Primavera (Mar-May)", "months": [3, 4, 5]},
    "client_2": {"name": "Verano (Jun-Ago)",    "months": [6, 7, 8]},
    "client_3": {"name": "Otoño (Sep-Nov)",     "months": [9, 10, 11]},
    "client_4": {"name": "Invierno (Dic-Feb)",  "months": [12, 1, 2]},
}

def load_full_normalized_dataset(base_dir: str) -> pd.DataFrame:
    """
    Reconstruye el dataset completo (9357 registros) a partir de las particiones existentes
    o desde data_raw/AirQualityUCI.csv si está disponible.
    """
    raw_candidates = [
        os.path.join(base_dir, "data_raw", "AirQualityUCI.csv"),
        os.path.join(os.path.dirname(base_dir), "data_raw", "AirQualityUCI.csv")
    ]
    for raw_path in raw_candidates:
        if os.path.exists(raw_path):
            df = pd.read_csv(raw_path, sep=';', decimal=',', encoding='latin1')
            unnamed_cols = [c for c in df.columns if 'Unnamed' in c or c.strip() == '']
            if unnamed_cols:
                df = df.drop(columns=unnamed_cols)
            df = df.dropna(how='all')
            df['Datetime'] = pd.to_datetime(
                df['Date'] + ' ' + df['Time'].str.replace('.', ':', regex=False),
                format='%d/%m/%Y %H:%M:%S',
                errors='coerce'
            )
            df = df.sort_values('Datetime').reset_index(drop=True)
            for col in FEATURES_TARGET:
                df[col] = df[col].astype(float)
                df.loc[df[col] <= -200, col] = np.nan
                df[col] = df[col].interpolate(method='linear', limit_direction='both')
                if df[col].isnull().sum() > 0:
                    df[col] = df[col].fillna(df[col].median())
            df = df.dropna(subset=FEATURES_TARGET).reset_index(drop=True)
            df['Datetime_str'] = df['Datetime'].dt.strftime('%Y-%m-%d %H:%M:%S')
            return df, False  # False = aún no normalizado

    # Si no está el archivo crudo, cargar desde los CSVs existentes ya normalizados
    csv_files = glob.glob(os.path.join(base_dir, "client", "local_data", "client_*", "non_iid_train.csv"))
    csv_files += [
        os.path.join(base_dir, "server", "global_val.csv"),
        os.path.join(base_dir, "server", "global_test.csv")
    ]
    dfs = [pd.read_csv(f) for f in csv_files if os.path.exists(f)]
    full_df = pd.concat(dfs, ignore_index=True).drop_duplicates(subset=['Datetime'])
    full_df['Datetime_dt'] = pd.to_datetime(full_df['Datetime'])
    full_df = full_df.sort_values('Datetime_dt').reset_index(drop=True)
    return full_df, True  # True = ya normalizado


def prepare_seasonal_4_clients(base_dir: str = None):
    if base_dir is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    print("=" * 70)
    print("PREPARACIÓN DE DATOS POR ESTACIONES (4 CLIENTES FEDERADOS)")
    print("=" * 70)

    df, already_normalized = load_full_normalized_dataset(base_dir)
    if 'Datetime_dt' not in df.columns:
        df['Datetime_dt'] = pd.to_datetime(df['Datetime'])
    df['Month'] = df['Datetime_dt'].dt.month
    df['Datetime'] = df['Datetime_dt'].dt.strftime('%Y-%m-%d %H:%M:%S')

    save_cols = ['Datetime'] + FEATURES_TARGET

    # Dividir por estación (70% train, 15% val, 15% test en cada estación)
    season_train_parts = {}
    season_val_parts = {}
    season_test_parts = {}

    for cid, info in SEASON_CLIENTS.items():
        s_df = df[df['Month'].isin(info['months'])].sort_values('Datetime_dt').reset_index(drop=True)
        n_total = len(s_df)
        n_train = int(n_total * 0.70)
        n_val = int(n_total * 0.15)

        season_train_parts[cid] = s_df.iloc[:n_train].copy().reset_index(drop=True)
        season_val_parts[cid] = s_df.iloc[n_train:n_train + n_val].copy().reset_index(drop=True)
        season_test_parts[cid] = s_df.iloc[n_train + n_val:].copy().reset_index(drop=True)

    # Si los datos venían crudos, ajustar StandardScaler sólo sobre la unión de entrenamientos
    if not already_normalized:
        all_train_raw = pd.concat(list(season_train_parts.values()), ignore_index=True)
        means = all_train_raw[FEATURES_TARGET].mean()
        stds = all_train_raw[FEATURES_TARGET].std().replace(0, 1.0)

        def normalize_df(d):
            norm = d.copy()
            for col in FEATURES_TARGET:
                norm[col] = (norm[col] - means[col]) / stds[col]
            return norm

        for cid in SEASON_CLIENTS:
            season_train_parts[cid] = normalize_df(season_train_parts[cid])
            season_val_parts[cid] = normalize_df(season_val_parts[cid])
            season_test_parts[cid] = normalize_df(season_test_parts[cid])

    # Guardar archivos por cliente y acumular validación/test global
    all_train_norm = pd.concat(list(season_train_parts.values()), ignore_index=True)
    global_val_df = pd.concat(list(season_val_parts.values()), ignore_index=True).sort_values('Datetime').reset_index(drop=True)
    global_test_df = pd.concat(list(season_test_parts.values()), ignore_index=True).sort_values('Datetime').reset_index(drop=True)

    # Partición IID entre los 4 clientes (sobre el conjunto total de entrenamiento)
    np.random.seed(42)
    shuffled_indices = np.random.permutation(len(all_train_norm))
    iid_splits = np.array_split(shuffled_indices, 4)

    for idx, (cid, info) in enumerate(SEASON_CLIENTS.items()):
        client_dir = os.path.join(base_dir, "client", "local_data", cid)
        os.makedirs(client_dir, exist_ok=True)

        train_seasonal = season_train_parts[cid][save_cols]
        val_seasonal = season_val_parts[cid][save_cols]
        train_iid = all_train_norm.iloc[iid_splits[idx]][save_cols].reset_index(drop=True)

        train_seasonal.to_csv(os.path.join(client_dir, "non_iid_train.csv"), index=False)
        val_seasonal.to_csv(os.path.join(client_dir, "local_val.csv"), index=False)
        train_iid.to_csv(os.path.join(client_dir, "iid_train.csv"), index=False)

        print(f"  - {cid} [{info['name']}]:")
        print(f"      Entrenamiento por Estación (non_iid_train.csv): {len(train_seasonal)} filas")
        print(f"      Validación Local (local_val.csv):               {len(val_seasonal)} filas")
        print(f"      Entrenamiento IID (iid_train.csv):              {len(train_iid)} filas")

    server_dir = os.path.join(base_dir, "server")
    os.makedirs(server_dir, exist_ok=True)
    global_val_df[save_cols].to_csv(os.path.join(server_dir, "global_val.csv"), index=False)
    global_test_df[save_cols].to_csv(os.path.join(server_dir, "global_test.csv"), index=False)

    print(f"\n  - Servidor Global:")
    print(f"      Validación Global (server/global_val.csv):      {len(global_val_df)} filas")
    print(f"      Prueba Global (server/global_test.csv):         {len(global_test_df)} filas")
    print("=" * 70)


if __name__ == "__main__":
    prepare_seasonal_4_clients()
