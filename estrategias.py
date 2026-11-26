"""
Las 4 estrategias del bot. Aquí no hay internet ni órdenes: solo matemáticas
sobre los precios de cierre de SPY.

Cada estrategia tiene su propia cartera virtual de $200.
"""

CAPITAL_INICIAL = 200.0

# Clave interna -> nombre que se ve en los resultados
ESTRATEGIAS = {
    "comprar_y_mantener": "Comprar y mantener",
    "tendencia": "Tendencia (precio > SMA200)",
    "cruce_dorado": "Cruce dorado (SMA50 > SMA200)",
    "comprar_caidas": "Comprar caídas (RSI-2)",
    "rapida": "⚡ Rápida (rompimiento de apertura)",
}

# ---- Reglas de la estrategia rápida (revisa SPY cada 15 minutos durante el día)
MINUTOS_RANGO = 30        # el "rango de apertura" son los primeros 30 minutos
ULTIMA_ENTRADA = 30       # no compra si faltan 30 minutos o menos para el cierre
SALIDA_ANTES_CIERRE = 15  # vende todo 15 minutos antes del cierre


# ---------------------------------------------------------------- indicadores

def sma(valores, n):
    """Promedio simple de los últimos n valores."""
    if len(valores) < n:
        return None
    return sum(valores[-n:]) / n


def rsi(valores, n=2):
    """RSI de Wilder (el clásico). Con n=2 es el RSI-2 de Larry Connors."""
    if len(valores) < n + 1:
        return None
    cambios = [valores[i] - valores[i - 1] for i in range(1, len(valores))]
    ganancias = [max(c, 0.0) for c in cambios]
    perdidas = [max(-c, 0.0) for c in cambios]
    prom_g = sum(ganancias[:n]) / n
    prom_p = sum(perdidas[:n]) / n
    for g, p in zip(ganancias[n:], perdidas[n:]):
        prom_g = (prom_g * (n - 1) + g) / n
        prom_p = (prom_p * (n - 1) + p) / n
    if prom_p == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + prom_g / prom_p)


def indicadores(cierres):
    """Calcula todo lo que necesitan las estrategias con el último cierre."""
    if len(cierres) < 201:
        raise ValueError(
            "Hacen falta al menos 201 cierres para el promedio de 200 días; "
            "llegaron %d." % len(cierres)
        )
    return {
        "precio": cierres[-1],
        "sma5": sma(cierres, 5),
        "sma50": sma(cierres, 50),
        "sma200": sma(cierres, 200),
        "rsi2": rsi(cierres, 2),
    }


# ---------------------------------------------------------------- decisiones

def quiere_estar_dentro(clave, ind, dentro_ahora):
    """True = la estrategia quiere tener SPY después de este cierre."""
    if clave == "comprar_y_mantener":
        return True
    if clave == "tendencia":
        return ind["precio"] > ind["sma200"]
    if clave == "cruce_dorado":
        return ind["sma50"] > ind["sma200"]
    if clave == "comprar_caidas":
        if dentro_ahora:
            # Salida: cuando cierra por encima del promedio de 5 días.
            return not (ind["precio"] > ind["sma5"])
        # Entrada: RSI-2 menor que 10 y precio sobre el promedio de 200 días.
        return ind["rsi2"] < 10 and ind["precio"] > ind["sma200"]
    if clave == "rapida":
        # Es de un solo día: después del cierre nunca se queda con SPY.
        return False
    raise ValueError("Estrategia desconocida: %s" % clave)


def decidir_rapida(dentro, entro_hoy, precio, alto, bajo, minutos_para_cierre):
    """
    Rompimiento de apertura, revisado cada 15 minutos.
    - Compra si SPY sube por encima del máximo de los primeros 30 minutos
      (una sola compra por día, y nunca en la última media hora).
    - Vende si SPY cae por debajo del mínimo de esos 30 minutos,
      o 15 minutos antes del cierre. Nunca duerme con SPY.
    Devuelve True si quiere tener SPY en este momento.
    """
    if dentro:
        if minutos_para_cierre <= SALIDA_ANTES_CIERRE:
            return False
        if precio < bajo:
            return False
        return True
    if entro_hoy or minutos_para_cierre <= ULTIMA_ENTRADA:
        return False
    return precio > alto


# ---------------------------------------------------------------- cartera virtual

def cartera_nueva():
    return {"efectivo": CAPITAL_INICIAL, "acciones": 0.0, "operaciones": 0}


def aplicar(cartera, quiere, precio):
    """Compra o vende TODO al precio de cierre. Devuelve 'COMPRA', 'VENTA' o None."""
    dentro = cartera["acciones"] > 0
    if quiere and not dentro:
        cartera["acciones"] = cartera["efectivo"] / precio
        cartera["efectivo"] = 0.0
        cartera["operaciones"] += 1
        return "COMPRA"
    if not quiere and dentro:
        cartera["efectivo"] = cartera["acciones"] * precio
        cartera["acciones"] = 0.0
        cartera["operaciones"] += 1
        return "VENTA"
    return None


def valor(cartera, precio):
    return cartera["efectivo"] + cartera["acciones"] * precio
