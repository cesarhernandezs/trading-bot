"""
Pruebas del bot sin internet y sin claves (usa un Alpaca falso).
GitHub Actions las corre antes del bot: si alguna falla, el bot no corre.
Para correrlas en la Mac:  python3 prueba.py
"""

import math
import random
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import bot
import estrategias as E

FALLOS = []


def revisar(condicion, descripcion):
    print(("  ✅ " if condicion else "  ❌ ") + descripcion)
    if not condicion:
        FALLOS.append(descripcion)


# ---------------------------------------------------------------- 1. indicadores
print("1. Indicadores")
revisar(E.sma([1, 2, 3, 4, 5], 5) == 3, "SMA de 1..5 es 3")
revisar(E.sma([1, 2], 5) is None, "SMA sin datos suficientes da None")
revisar(E.rsi(list(range(1, 30)), 2) == 100.0, "RSI-2 de una subida continua es 100")
revisar(E.rsi(list(range(30, 1, -1)), 2) < 0.001, "RSI-2 de una bajada continua es 0")
revisar(abs(E.rsi([10, 11, 10], 2) - 50) < 1e-9, "RSI-2 de +1 y -1 es 50")

# ---------------------------------------------------------------- 2. decisiones
print("2. Decisiones de las estrategias")
base = {"precio": 100, "sma5": 101, "sma50": 99, "sma200": 95, "rsi2": 5}
revisar(E.quiere_estar_dentro("comprar_y_mantener", base, False), "Comprar y mantener siempre dentro")
revisar(E.quiere_estar_dentro("tendencia", base, False), "Tendencia: precio 100 > SMA200 95 -> dentro")
revisar(not E.quiere_estar_dentro("tendencia", dict(base, sma200=105), True), "Tendencia: bajo SMA200 -> fuera")
revisar(E.quiere_estar_dentro("cruce_dorado", base, False), "Cruce dorado: SMA50 > SMA200 -> dentro")
revisar(not E.quiere_estar_dentro("cruce_dorado", dict(base, sma50=90), True), "Cruce dorado: SMA50 < SMA200 -> fuera")
revisar(E.quiere_estar_dentro("comprar_caidas", base, False), "Caídas: RSI 5 < 10 y sobre SMA200 -> compra")
revisar(not E.quiere_estar_dentro("comprar_caidas", dict(base, rsi2=15), False), "Caídas: RSI 15 -> no compra")
revisar(not E.quiere_estar_dentro("comprar_caidas", dict(base, sma200=105), False), "Caídas: bajo SMA200 -> no compra")
revisar(E.quiere_estar_dentro("comprar_caidas", dict(base, rsi2=50), True), "Caídas: dentro y precio <= SMA5 -> sigue dentro")
revisar(not E.quiere_estar_dentro("comprar_caidas", dict(base, sma5=99), True), "Caídas: cierra sobre SMA5 -> vende")

# ---------------------------------------------------------------- 3. límite de $200
print("3. Límite de $200")
revisar(bot.calcular_compra(200, 0) == 200, "Con $200 y nada invertido compra $200")
revisar(bot.calcular_compra(5000, 0) == 200, "Con $5.000 de efectivo igual compra solo $200")
revisar(bot.calcular_compra(150.555, 0) == 150.55, "Con $150.555 compra $150.55 (redondea abajo)")
revisar(bot.calcular_compra(500, 120) == 80, "Con $120 ya invertidos solo agrega $80")
revisar(bot.calcular_compra(500, 250) == 0, "Con $250 ya invertidos no compra nada")
revisar(bot.calcular_compra(500, 0, limite=10000) == 200, "Aunque alguien pida $10.000, el tope sigue en $200")

# ---------------------------------------------------------------- 4. simulación larga
print("4. Simulación de 3 años con precios inventados")
random.seed(7)
precios = [400.0]
for _ in range(800):
    precios.append(precios[-1] * math.exp(random.gauss(0.0003, 0.012)))
carteras = {k: E.cartera_nueva() for k in E.ESTRATEGIAS}
for i in range(201, len(precios) + 1):
    ind = E.indicadores(precios[:i])
    for k, c in carteras.items():
        E.aplicar(c, E.quiere_estar_dentro(k, ind, c["acciones"] > 0), ind["precio"])
final = precios[-1]
esperado = 200 * final / precios[200]
revisar(abs(E.valor(carteras["comprar_y_mantener"], final) - esperado) < 1e-6,
        "Comprar y mantener sigue exactamente al SPY")
revisar(all(E.valor(c, final) > 0 for c in carteras.values()), "Ninguna cartera queda negativa")
revisar(carteras["comprar_caidas"]["operaciones"] > 4, "Comprar caídas hizo varias operaciones (%d)"
        % carteras["comprar_caidas"]["operaciones"])
for k, c in carteras.items():
    print("     %-32s %s (%d operaciones)" % (E.ESTRATEGIAS[k], bot.dinero(E.valor(c, final)), c["operaciones"]))


# ---------------------------------------------------------------- 5. bot completo con Alpaca falso
print("5. Bot completo con un Alpaca falso")


class AlpacaFalso:
    def __init__(self, precios, ultimo_dia, cuenta="PA35KLRFN", efectivo=200.0):
        self.dias = []
        d = ultimo_dia
        while len(self.dias) < len(precios):
            if d.weekday() < 5:
                self.dias.insert(0, d)
            d -= timedelta(days=1)
        self.precios = precios
        self.numero = cuenta
        self.efectivo = efectivo
        self.spy = 0.0
        self.abiertas = []
        self.ordenes = []

    def __call__(self, metodo, url, datos=None):
        assert url.startswith(bot.URL_PRACTICA) or url.startswith(bot.URL_DATOS), url
        ruta = url.split("?")[0]
        if ruta.endswith("/v2/calendar"):
            return [{"date": d.isoformat(), "open": "09:30", "close": "16:00"} for d in self.dias[-8:]]
        if "/trades/latest" in ruta:
            return {"trade": {"p": self.vivo}}
        if "/bars" in ruta and "timeframe=5Min" in url:  # 9:30, 9:55 y 10:00 (esta última no cuenta)
            return {"bars": [{"t": "2026-11-25T14:30:00Z", "h": 500, "l": 497},
                             {"t": "2026-11-25T14:55:00Z", "h": 501, "l": 495},
                             {"t": "2026-11-25T15:00:00Z", "h": 600, "l": 400}]}
        if "/bars" in ruta:
            return {"bars": [{"t": "%sT05:00:00Z" % d.isoformat(), "c": p} for d, p in zip(self.dias, self.precios)],
                    "next_page_token": None}
        if ruta.endswith("/v2/account"):
            return {"account_number": self.numero, "status": "ACTIVE", "trading_blocked": False,
                    "cash": str(self.efectivo), "non_marginable_buying_power": str(self.efectivo),
                    "equity": str(self.efectivo + self.spy * self.precios[-1])}
        if ruta.endswith("/v2/positions") and metodo == "GET":
            if not self.spy:
                return []
            return [{"symbol": "SPY", "qty": str(self.spy), "market_value": str(self.spy * self.precios[-1])}]
        if ruta.endswith("/v2/orders") and metodo == "GET":
            return self.abiertas
        if ruta.endswith("/v2/orders") and metodo == "POST":
            assert float(datos["notional"]) <= 200, "¡Orden de más de $200!"
            self.ordenes.append(("COMPRA", float(datos["notional"])))
            self.abiertas.append({"id": "x"})
            return {"id": "orden-1"}
        if ruta.endswith("/v2/positions/SPY") and metodo == "DELETE":
            self.ordenes.append(("VENTA", self.spy))
            return {"id": "orden-2"}
        raise AssertionError("Llamada no esperada: %s %s" % (metodo, url))


def correr_bot(falso, config, hora):
    carpeta = Path(tempfile.mkdtemp())
    if config is not None:
        bot.guardar_json(carpeta / "config.json", config)
    bot.CARPETA, bot.pedir, bot.ahora = carpeta, falso, lambda: hora
    error = None
    try:
        bot.main()
    except SystemExit as e:
        error = e
    return carpeta, error


ultimo = date(2026, 11, 25)
despues_cierre = datetime(2026, 11, 25, 17, 30, tzinfo=bot.ET)
subida = [300 + i * 0.5 for i in range(300)]

# 5a. Sin estrategia elegida: no envía órdenes
falso = AlpacaFalso(subida, ultimo)
carpeta, err = correr_bot(falso, {"estrategia_real": None}, despues_cierre)
revisar(falso.ordenes == [], "Sin estrategia elegida no envía órdenes")
revisar((carpeta / "RESULTADOS.md").exists() and (carpeta / "historial.csv").exists(),
        "Escribe RESULTADOS.md e historial.csv")
estado = bot.leer_json(carpeta / "estado.json", {})
revisar(estado.get("ultima_fecha") == "2026-11-25", "Procesa el día correcto (25 nov)")

# 5b. Con 'tendencia' elegida y precio subiendo: compra $200, una sola vez
falso = AlpacaFalso(subida, ultimo)
carpeta, err = correr_bot(falso, {"estrategia_real": "tendencia"}, despues_cierre)
revisar(falso.ordenes == [("COMPRA", 200.0)], "Tendencia elegida: envía 1 compra de $200")
bot.main()  # segunda corrida el mismo día
revisar(len(falso.ordenes) == 1, "Si corre dos veces el mismo día no compra dos veces")

# 5c. Ya tiene SPY y la tendencia se rompe: vende todo
bajada = [450 - i * 0.5 for i in range(300)]
falso = AlpacaFalso(bajada, ultimo)
falso.spy, falso.efectivo = 0.5, 0.0
carpeta = Path(tempfile.mkdtemp())
bot.guardar_json(carpeta / "config.json", {"estrategia_real": "tendencia"})
bot.guardar_json(carpeta / "estado.json", dict(bot.estado_nuevo(), inicio="2026-01-02", ultima_fecha="2026-11-24",
                 carteras=dict(bot.estado_nuevo()["carteras"], tendencia={"efectivo": 0.0, "acciones": 0.5, "operaciones": 1})))
bot.CARPETA, bot.pedir = carpeta, falso
bot.main()
revisar(falso.ordenes and falso.ordenes[0][0] == "VENTA", "Tendencia rota: vende todo el SPY")

# 5d. Claves de otra cuenta: no opera
falso = AlpacaFalso(subida, ultimo, cuenta="PA_OTRA")
carpeta, err = correr_bot(falso, {"estrategia_real": "tendencia"}, despues_cierre)
revisar(falso.ordenes == [] and err is not None, "Con claves de otra cuenta no opera y avisa del error")

# 5e. Día festivo / antes del cierre: usa el último día ya cerrado
antes_cierre = datetime(2026, 11, 25, 15, 0, tzinfo=bot.ET)
falso = AlpacaFalso(subida, ultimo)
try:
    correr_bot(falso, None, antes_cierre)
    revisar(False, "Antes del cierre no usa la barra del día en curso")
except RuntimeError as e:
    revisar("esperaba 2026-11-24" in str(e), "Antes del cierre espera el día anterior (no inventa datos)")

# ---------------------------------------------------------------- 6. estrategia rápida
print("6. Estrategia rápida (cada 15 minutos)")
revisar(E.decidir_rapida(False, False, 502, 501, 495, 300), "Rápida: rompe el máximo -> compra")
revisar(not E.decidir_rapida(False, False, 500, 501, 495, 300), "Rápida: dentro del rango -> espera")
revisar(not E.decidir_rapida(False, True, 502, 501, 495, 300), "Rápida: ya compró hoy -> no repite")
revisar(not E.decidir_rapida(False, False, 502, 501, 495, 25), "Rápida: última media hora -> no compra")
revisar(not E.decidir_rapida(True, True, 494, 501, 495, 300), "Rápida: cae bajo el mínimo -> vende")
revisar(not E.decidir_rapida(True, True, 510, 501, 495, 10), "Rápida: 15 min antes del cierre -> vende")
revisar(E.decidir_rapida(True, True, 498, 501, 495, 300), "Rápida: dentro y en rango -> sigue")

falso = AlpacaFalso(subida, ultimo)
carpeta, err = correr_bot(falso, {"estrategia_real": None}, despues_cierre)  # corrida diaria previa


def revision(hora_txt, precio):
    h, m = (int(x) for x in hora_txt.split(":"))
    falso.vivo = precio
    bot.ahora = lambda: datetime(2026, 11, 25, h, m, tzinfo=bot.ET)
    codigos.append(bot.main_rapida())
    return bot.leer_json(carpeta / "estado.json", {})


codigos = []


est = revision("09:45", 999)
revisar("rapida_dia" not in est and codigos[-1] == bot.ESPERANDO, "Antes de las 10:00 espera sin hacer nada")
est = revision("10:07", 500)
revisar(est["rapida_dia"]["alto"] == 501 and est["rapida_dia"]["bajo"] == 495,
        "Calcula el rango solo con los primeros 30 minutos")
revisar(est["carteras"]["rapida"]["acciones"] == 0, "En rango: no compra")
est = revision("10:22", 502)
revisar(est["carteras"]["rapida"]["acciones"] > 0 and codigos[-1] == bot.OPERO, "Rompe el máximo: compra virtual")
est = revision("11:07", 494)
revisar(est["carteras"]["rapida"]["acciones"] == 0, "Cae bajo el mínimo: vende virtual")
est = revision("11:22", 503)
revisar(est["carteras"]["rapida"]["acciones"] == 0, "No vuelve a comprar el mismo día")
revisar(abs(est["carteras"]["rapida"]["efectivo"] - 200 * 494 / 502) < 1e-6, "Las cuentas de la rápida cuadran")
revisar(falso.ordenes == [], "La rápida nunca envía órdenes a Alpaca")
est = revision("16:05", 503)
revisar(codigos[-1] == bot.TERMINO_HOY, "Después del cierre avisa que terminó por hoy")
revisar("Rápida: revisión durante el día" in (carpeta / "RESULTADOS.md").read_text(encoding="utf-8"),
        "RESULTADOS.md muestra la rápida")

falso = AlpacaFalso(subida, ultimo)
carpeta, err = correr_bot(falso, {"estrategia_real": "rapida"}, despues_cierre)
revisar(falso.ordenes == [] and "solo virtual" in (carpeta / "RESULTADOS.md").read_text(encoding="utf-8"),
        "Si alguien elige la rápida en config.json, no envía órdenes y avisa")

carpeta = Path(tempfile.mkdtemp())
(carpeta / "historial.csv").write_text("fecha,spy,comprar_y_mantener,tendencia,cruce_dorado,comprar_caidas,cuenta_alpaca\n"
                                       "2026-11-25,716.70,200.00,200.00,200.00,200.00,200.00\n", encoding="utf-8")
bot.CARPETA = carpeta
bot.agregar_historial(bot.estado_nuevo(), {"precio": 700.0}, "2026-11-27", None)
lineas = (carpeta / "historial.csv").read_text(encoding="utf-8").splitlines()
revisar(lineas[0].endswith("comprar_caidas,rapida,cuenta_alpaca") and lineas[1].endswith("200.00,,200.00")
        and len(lineas) == 3, "historial.csv agrega la columna nueva sin perder lo anterior")

# 7. Si GitHub se salta días, la corrida diaria los recupera
print("7. Recuperar días saltados")
falso = AlpacaFalso(subida, ultimo)
carpeta = Path(tempfile.mkdtemp())
bot.guardar_json(carpeta / "estado.json", dict(bot.estado_nuevo(), inicio="2026-11-20", ultima_fecha="2026-11-20"))
bot.CARPETA, bot.pedir, bot.ahora = carpeta, falso, lambda: despues_cierre
bot.main()
est = bot.leer_json(carpeta / "estado.json", {})
filas = (carpeta / "historial.csv").read_text(encoding="utf-8").splitlines()
revisar(est["ultima_fecha"] == "2026-11-25" and [f.split(",")[0] for f in filas[1:]] == ["2026-11-23", "2026-11-24", "2026-11-25"],
        "Se saltaron 3 días: los procesa en orden (23, 24 y 25 nov)")
revisar("recuperé 3 días" in (carpeta / "RESULTADOS.md").read_text(encoding="utf-8"), "Avisa en RESULTADOS.md que recuperó días")

# 5f. Una dirección que no sea de práctica se bloquea
bot_pedir_real = __import__("importlib").reload(bot).pedir
try:
    bot_pedir_real("GET", "https://api.alpaca.markets/v2/account")
    revisar(False, "Bloquea la dirección de dinero real")
except RuntimeError:
    revisar(True, "Bloquea la dirección de dinero real")

print()
if FALLOS:
    print("❌ %d prueba(s) fallaron." % len(FALLOS))
    raise SystemExit(1)
print("✅ Todas las pruebas pasaron.")
