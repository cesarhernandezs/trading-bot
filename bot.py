"""
Bot de trading de PRÁCTICA (paper trading) para SPY.

Corre una vez al día después del cierre (GitHub Actions):
  1. Baja los precios diarios de SPY desde Alpaca.
  2. Mueve las 4 carteras virtuales de $200 (ver estrategias.py).
  3. Si en config.json hay una estrategia elegida, copia su posición en la
     cuenta de práctica de Alpaca, sin pasar nunca de $200.
  4. Escribe RESULTADOS.md (para verlo en el iPhone), historial.csv y estado.json.

Seguridad:
  - La dirección de Alpaca está fija en la de PRÁCTICA. No hay forma de
    apuntar a dinero real sin cambiar este archivo.
  - Solo opera si la cuenta es la de práctica "Bot 200" (PA35KLRFN).
  - Nunca compra por más de $200 en total.
  - Las claves solo se leen de variables de entorno (GitHub Secrets).
"""

import csv
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import estrategias as E

# ---------------------------------------------------------------- reglas fijas
URL_PRACTICA = "https://paper-api.alpaca.markets"   # SOLO práctica
URL_DATOS = "https://data.alpaca.markets"
CUENTA_PRACTICA = "PA35KLRFN"                        # cuenta "Bot 200"
LIMITE_DOLARES = 200.0                               # tope total invertido
SIMBOLO = "SPY"

ET = ZoneInfo("America/New_York")
CARPETA = Path(__file__).resolve().parent


class ErrorAlpaca(Exception):
    def __init__(self, codigo, texto):
        super().__init__("Alpaca respondió %s: %s" % (codigo, texto))
        self.codigo = codigo


# ---------------------------------------------------------------- utilidades

def ahora():
    return datetime.now(ET)


def leer_json(ruta, por_defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return por_defecto


def guardar_json(ruta, datos):
    Path(ruta).write_text(json.dumps(datos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def dinero(x):
    return "$%s" % format(x, ",.2f")


def porcentaje(x):
    return "%+.2f%%" % x


def calcular_compra(efectivo, ya_invertido, limite=LIMITE_DOLARES):
    """Cuánto se puede comprar sin pasar del límite. Redondea hacia abajo al centavo."""
    limite = min(limite, LIMITE_DOLARES)  # nunca más de $200, aunque alguien cambie el parámetro
    disponible = min(limite - ya_invertido, efectivo)
    if disponible <= 0:
        return 0.0
    return math.floor(disponible * 100) / 100


# ---------------------------------------------------------------- Alpaca

def pedir(metodo, url, datos=None):
    if not (url.startswith(URL_PRACTICA) or url.startswith(URL_DATOS)):
        raise RuntimeError("Dirección no permitida: solo se usa la cuenta de práctica.")
    clave = os.environ.get("ALPACA_API_KEY_ID", "").strip()
    secreto = os.environ.get("ALPACA_API_SECRET_KEY", "").strip()
    if not clave or not secreto:
        raise RuntimeError(
            "Faltan las claves. Agrega ALPACA_API_KEY_ID y ALPACA_API_SECRET_KEY "
            "como GitHub Secrets del repositorio."
        )
    cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
    req = urllib.request.Request(url, data=cuerpo, method=metodo, headers={
        "APCA-API-KEY-ID": clave,
        "APCA-API-SECRET-KEY": secreto,
        "Accept": "application/json",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            texto = r.read().decode("utf-8")
            return json.loads(texto) if texto.strip() else None
    except urllib.error.HTTPError as e:
        raise ErrorAlpaca(e.code, e.read().decode("utf-8", "replace")[:300])


def ultima_sesion_cerrada():
    """Fecha (AAAA-MM-DD) del último día de bolsa que ya cerró (cuenta feriados y medios días)."""
    momento = ahora()
    hoy = momento.date()
    q = urllib.parse.urlencode({"start": (hoy - timedelta(days=10)).isoformat(), "end": hoy.isoformat()})
    dias = pedir("GET", URL_PRACTICA + "/v2/calendar?" + q) or []
    for dia in reversed(dias):
        f = date.fromisoformat(dia["date"])
        h, m = (int(x) for x in dia["close"].split(":")[:2])
        cierre = datetime(f.year, f.month, f.day, h, m, tzinfo=ET) + timedelta(minutes=20)
        if momento >= cierre:
            return dia["date"]
    raise RuntimeError("No encontré ningún día de bolsa cerrado en los últimos 10 días.")


def barras_spy():
    """Lista de (fecha, cierre ajustado) de SPY, del más viejo al más nuevo."""
    fin = (datetime.now(timezone.utc) - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    inicio = (date.today() - timedelta(days=450)).isoformat()
    for feed in ("sip", "iex"):  # el plan gratis permite SIP con 15 min de atraso; IEX de respaldo
        barras, token = [], None
        try:
            while True:
                params = {"timeframe": "1Day", "start": inicio, "end": fin, "adjustment": "all",
                          "feed": feed, "limit": 10000}
                if token:
                    params["page_token"] = token
                r = pedir("GET", "%s/v2/stocks/%s/bars?%s" % (URL_DATOS, SIMBOLO, urllib.parse.urlencode(params)))
                for b in r.get("bars") or []:
                    t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
                    barras.append((t.date().isoformat(), float(b["c"])))
                token = r.get("next_page_token")
                if not token:
                    break
            return barras
        except ErrorAlpaca as e:
            if e.codigo == 403 and feed == "sip":
                print("Aviso: SIP no permitido, uso IEX.")
                continue
            raise
    return []


def cuenta_y_posiciones():
    cuenta = pedir("GET", URL_PRACTICA + "/v2/account")
    if cuenta.get("account_number") != CUENTA_PRACTICA:
        raise RuntimeError("Las claves no son de la cuenta de práctica %s. No hago nada." % CUENTA_PRACTICA)
    posiciones = pedir("GET", URL_PRACTICA + "/v2/positions") or []
    return cuenta, posiciones


def resumen_cuenta(cuenta, posiciones):
    spy = next((p for p in posiciones if p.get("symbol") == SIMBOLO), None)
    return {
        "valor": float(cuenta.get("equity") or 0),
        "efectivo": float(cuenta.get("cash") or 0),
        "spy_valor": float(spy["market_value"]) if spy else 0.0,
        "spy_acciones": float(spy["qty"]) if spy else 0.0,
    }


def iso_utc(momento):
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sesion_de_hoy():
    """(fecha, apertura, cierre) de hoy si hay bolsa; None si es feriado o fin de semana."""
    hoy = ahora().date()
    q = urllib.parse.urlencode({"start": hoy.isoformat(), "end": hoy.isoformat()})
    for dia in pedir("GET", URL_PRACTICA + "/v2/calendar?" + q) or []:
        if dia["date"] == hoy.isoformat():
            def hora(txt):
                h, m = (int(x) for x in txt.split(":")[:2])
                return datetime(hoy.year, hoy.month, hoy.day, h, m, tzinfo=ET)
            return dia["date"], hora(dia["open"]), hora(dia["close"])
    return None


def rango_apertura(apertura):
    """Máximo y mínimo de SPY en los primeros 30 minutos (datos en vivo de IEX)."""
    fin = apertura + timedelta(minutes=E.MINUTOS_RANGO)
    q = urllib.parse.urlencode({"timeframe": "5Min", "start": iso_utc(apertura), "end": iso_utc(fin),
                                "feed": "iex", "limit": 100})
    r = pedir("GET", "%s/v2/stocks/%s/bars?%s" % (URL_DATOS, SIMBOLO, q))
    barras = [b for b in (r.get("bars") or [])
              if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) < fin]
    if not barras:
        raise RuntimeError("No hay datos de la primera media hora de hoy.")
    return max(float(b["h"]) for b in barras), min(float(b["l"]) for b in barras)


def precio_actual():
    r = pedir("GET", "%s/v2/stocks/%s/trades/latest?feed=iex" % (URL_DATOS, SIMBOLO))
    return float(r["trade"]["p"])


def leer_cuenta():
    cuenta, posiciones = cuenta_y_posiciones()
    return {"resumen": resumen_cuenta(cuenta, posiciones), "ordenes": []}


def sincronizar_cuenta(quiere_dentro):
    """Hace que la cuenta de práctica tenga (o no) SPY igual que la estrategia elegida."""
    cuenta, posiciones = cuenta_y_posiciones()
    if cuenta.get("status") != "ACTIVE" or cuenta.get("trading_blocked"):
        raise RuntimeError("La cuenta de práctica no está activa para operar.")
    resultado = {"resumen": resumen_cuenta(cuenta, posiciones), "ordenes": []}

    abiertas = pedir("GET", URL_PRACTICA + "/v2/orders?" + urllib.parse.urlencode(
        {"status": "open", "symbols": SIMBOLO})) or []
    if abiertas:
        resultado["mensaje"] = "Hay una orden pendiente de SPY; espero a que se ejecute."
        return resultado

    tiene_spy = resultado["resumen"]["spy_acciones"] > 0
    if quiere_dentro and not tiene_spy:
        ya_invertido = sum(abs(float(p.get("market_value") or 0)) for p in posiciones)
        efectivo = min(float(cuenta.get("cash") or 0),
                       float(cuenta.get("non_marginable_buying_power") or cuenta.get("cash") or 0))
        monto = calcular_compra(efectivo, ya_invertido)
        if monto < 1:
            resultado["mensaje"] = "La estrategia quiere comprar, pero no hay efectivo dentro del límite de $200."
            return resultado
        if monto > LIMITE_DOLARES:  # doble candado
            raise RuntimeError("Bloqueado: la compra pasaría de $200.")
        orden = pedir("POST", URL_PRACTICA + "/v2/orders", {
            "symbol": SIMBOLO, "notional": "%.2f" % monto, "side": "buy",
            "type": "market", "time_in_force": "day",
        })
        resultado["ordenes"].append("COMPRA %s de SPY" % dinero(monto))
        resultado["mensaje"] = "Orden de COMPRA por %s enviada (se ejecuta en la apertura). Id %s" % (
            dinero(monto), orden.get("id", "?"))
    elif not quiere_dentro and tiene_spy:
        orden = pedir("DELETE", URL_PRACTICA + "/v2/positions/" + SIMBOLO)
        resultado["ordenes"].append("VENTA de todo el SPY")
        resultado["mensaje"] = "Orden de VENTA de todo el SPY enviada (se ejecuta en la apertura). Id %s" % (
            (orden or {}).get("id", "?"))
    else:
        resultado["mensaje"] = "Sin cambios: la cuenta ya está igual que la estrategia."
    return resultado


# ---------------------------------------------------------------- archivos de resultados

def estado_nuevo():
    return {"inicio": None, "ultima_fecha": None,
            "carteras": {k: E.cartera_nueva() for k in E.ESTRATEGIAS},
            "operaciones": []}


def escribir_resultados(estado, ind, fecha, real, cuenta, avisos, resumen_github=True):
    precio = ind["precio"]
    L = []
    L.append("# 📈 Bot de práctica · SPY")
    L.append("")
    L.append("**Cierre del %s** · SPY %s" % (fecha, dinero(precio)))
    L.append("")
    L.append("_Solo práctica (paper trading). Cada estrategia empezó con $200 virtuales el %s; "
             "la rápida, %s._" % (estado["inicio"], ("el " + estado["inicio_rapida"]) if estado.get("inicio_rapida")
                                   else "el próximo día de bolsa"))
    L.append("")
    dia = estado.get("rapida_dia") or {}
    for a in avisos:
        L.append("> ⚠️ %s" % a)
        L.append("")
    L.append("| Estrategia | Ahora | Valor | Ganancia |")
    L.append("|---|---|---:|---:|")
    for clave, nombre in E.ESTRATEGIAS.items():
        c = estado["carteras"][clave]
        # La rápida, si está dentro durante el día, se valora con el último precio en vivo.
        p = dia.get("ultimo_precio", precio) if (clave == "rapida" and c["acciones"] > 0) else precio
        v = E.valor(c, p)
        marca = "⭐ " if clave == real else ""
        ahora_txt = "Dentro" if c["acciones"] > 0 else "Fuera"
        L.append("| %s%s | %s | %s | %s |" % (marca, nombre, ahora_txt, dinero(v),
                                             porcentaje((v / E.CAPITAL_INICIAL - 1) * 100)))
    L.append("")
    L.append("⭐ = la que envía órdenes de práctica a Alpaca." if real
             else "Ninguna estrategia envía órdenes todavía (se elige en `config.json`).")
    L.append("")
    L.append("## ⚡ Rápida: revisión durante el día")
    L.append("")
    if dia:
        rapida_dentro = estado["carteras"]["rapida"]["acciones"] > 0
        L.append("- Día: %s · rango de los primeros 30 min: **%s a %s**" % (
            dia["fecha"], dinero(dia["bajo"]), dinero(dia["alto"])))
        L.append("- Regla: compra si SPY pasa de %s; vende si baja de %s o 15 min antes del cierre." % (
            dinero(dia["alto"]), dinero(dia["bajo"])))
        if dia.get("ultima_hora"):
            L.append("- Última revisión: %s (Nueva York) · SPY %s · **%s**" % (
                dia["ultima_hora"], dinero(dia["ultimo_precio"]), "Dentro" if rapida_dentro else "Fuera"))
    else:
        L.append("Empieza el próximo día de bolsa: revisa SPY cada 5 minutos mientras la bolsa está abierta.")
    L.append("")
    L.append("## Cuenta de práctica Alpaca (Bot 200)")
    L.append("")
    r = (cuenta or {}).get("resumen")
    if r:
        L.append("- Valor total: **%s**" % dinero(r["valor"]))
        L.append("- Efectivo: %s" % dinero(r["efectivo"]))
        L.append("- SPY: %s" % ("%.4f acciones (%s)" % (r["spy_acciones"], dinero(r["spy_valor"]))
                                if r["spy_acciones"] else "sin posición"))
    if (cuenta or {}).get("mensaje"):
        L.append("- Hoy: %s" % cuenta["mensaje"])
    L.append("")
    L.append("## Indicadores de SPY")
    L.append("")
    L.append("| SMA5 | SMA50 | SMA200 | RSI-2 |")
    L.append("|---:|---:|---:|---:|")
    L.append("| %.2f | %.2f | %.2f | %.1f |" % (ind["sma5"], ind["sma50"], ind["sma200"], ind["rsi2"]))
    L.append("")
    L.append("## Últimas operaciones virtuales")
    L.append("")
    ops = estado["operaciones"][-10:]
    if ops:
        L.append("| Fecha | Estrategia | Acción | Precio |")
        L.append("|---|---|---|---:|")
        for o in reversed(ops):
            L.append("| %s | %s | %s | %s |" % (o["fecha"], E.ESTRATEGIAS.get(o["estrategia"], o["estrategia"]),
                                              o["accion"], dinero(o["precio"])))
    else:
        L.append("Todavía ninguna.")
    L.append("")
    L.append("_Actualizado: %s (hora de Nueva York)._" % ahora().strftime("%Y-%m-%d %H:%M"))
    texto = "\n".join(L) + "\n"
    (CARPETA / "RESULTADOS.md").write_text(texto, encoding="utf-8")
    resumen_gh = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen_gh and resumen_github:
        with open(resumen_gh, "a", encoding="utf-8") as f:
            f.write(texto)
    return texto


def agregar_historial(estado, ind, fecha, cuenta):
    ruta = CARPETA / "historial.csv"
    encabezado = ["fecha", "spy"] + list(E.ESTRATEGIAS) + ["cuenta_alpaca"]
    filas = []
    if ruta.exists():
        with open(ruta, newline="", encoding="utf-8") as f:
            filas = list(csv.reader(f))
    if not filas:
        filas = [encabezado]
    elif filas[0] != encabezado:  # se agregó una estrategia: se acomodan las columnas
        viejo = filas[0]
        filas = [encabezado] + [[dict(zip(viejo, fila)).get(c, "") for c in encabezado] for fila in filas[1:]]
    r = (cuenta or {}).get("resumen")
    filas.append([fecha, "%.2f" % ind["precio"]]
                 + ["%.2f" % E.valor(estado["carteras"][k], ind["precio"]) for k in E.ESTRATEGIAS]
                 + ["%.2f" % r["valor"] if r else ""])
    with open(ruta, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(filas)


# ---------------------------------------------------------------- programa principal

def main():
    avisos = []
    config = leer_json(CARPETA / "config.json", {})
    real = config.get("estrategia_real") or None
    if real is not None and real not in E.ESTRATEGIAS:
        avisos.append("config.json: la estrategia '%s' no existe. No se envían órdenes." % real)
        real = None
    if real == "rapida":
        avisos.append("La rápida es solo virtual: comprar y vender el mismo día puede bloquear la cuenta "
                      "por la regla de day trading (PDT). No se envían órdenes.")
        real = None

    estado = leer_json(CARPETA / "estado.json", None) or estado_nuevo()
    for k in E.ESTRATEGIAS:
        estado["carteras"].setdefault(k, E.cartera_nueva())

    fecha = ultima_sesion_cerrada()
    barras = barras_spy()
    if not barras or barras[-1][0] != fecha:
        raise RuntimeError("Faltan datos: la última barra es %s y esperaba %s. No cambio nada."
                           % (barras[-1][0] if barras else "ninguna", fecha))
    fechas = [f for f, _ in barras]
    cierres = [c for _, c in barras]
    ind = E.indicadores(cierres)

    # Días por procesar: normalmente uno. Si GitHub se saltó corridas, recupera los que faltan (hasta 15).
    ultima = estado.get("ultima_fecha")
    pendientes = [i for i, f in enumerate(fechas) if f > ultima][-15:] if ultima else [len(fechas) - 1]
    dias_nuevos = []
    for i in pendientes:
        f = fechas[i]
        ind_dia = E.indicadores(cierres[:i + 1])
        if not estado.get("inicio"):
            estado["inicio"] = f
        for clave in E.ESTRATEGIAS:
            cartera = estado["carteras"][clave]
            quiere = E.quiere_estar_dentro(clave, ind_dia, cartera["acciones"] > 0)
            accion = E.aplicar(cartera, quiere, ind_dia["precio"])
            if accion:
                estado["operaciones"].append({"fecha": f, "estrategia": clave,
                                              "accion": accion, "precio": round(ind_dia["precio"], 2)})
        estado["ultima_fecha"] = f
        dias_nuevos.append((f, ind_dia, json.loads(json.dumps({"carteras": estado["carteras"]}))))
        print("Día %s procesado. SPY %.2f" % (f, ind_dia["precio"]))
    estado["operaciones"] = estado["operaciones"][-300:]
    if len(dias_nuevos) > 1:
        avisos.append("GitHub se saltó corridas: recuperé %d días seguidos." % len(dias_nuevos))
    if not dias_nuevos:
        print("El día %s ya estaba procesado; solo reviso la cuenta." % fecha)

    hubo_error = False
    try:
        if real:
            cuenta = sincronizar_cuenta(estado["carteras"][real]["acciones"] > 0)
        else:
            cuenta = leer_cuenta()
            cuenta["mensaje"] = "Solo lectura: ninguna estrategia envía órdenes todavía."
    except Exception as e:  # el resto de resultados se guarda igual
        hubo_error = True
        cuenta = {"mensaje": "⚠️ Error con la cuenta de Alpaca: %s" % e}

    estado["ultimo_ind"] = ind          # lo usa la revisión rápida para reescribir RESULTADOS.md
    estado["ultima_cuenta"] = cuenta
    guardar_json(CARPETA / "estado.json", estado)
    for f, ind_dia, foto in dias_nuevos:
        agregar_historial(foto, ind_dia, f, cuenta if f == fecha else None)
    print(escribir_resultados(estado, ind, fecha, real, cuenta, avisos))
    if hubo_error:
        sys.exit(1)  # GitHub avisa por correo/app que algo falló


# Códigos de salida de la revisión rápida (los usa el ciclo de GitHub Actions)
REVISO, TERMINO_HOY, ESPERANDO, OPERO = 0, 10, 11, 12


def main_rapida():
    """
    Una revisión de la estrategia rápida. GitHub Actions la repite cada 5 minutos con la bolsa abierta.
    Solo mueve la cartera virtual rápida; nunca envía órdenes.
    """
    sesion = sesion_de_hoy()
    if not sesion:
        print("Hoy no hay bolsa.")
        return TERMINO_HOY
    hoy, apertura, cierre = sesion
    momento = ahora()
    if momento < apertura + timedelta(minutes=E.MINUTOS_RANGO):
        print("%s · todavía no termina la primera media hora de bolsa." % momento.strftime("%H:%M"))
        return ESPERANDO
    estado = leer_json(CARPETA / "estado.json", None)
    if not estado or not estado.get("ultimo_ind"):
        print("Falta la corrida diaria de después del cierre; espero a que corra.")
        return TERMINO_HOY
    estado["carteras"].setdefault("rapida", E.cartera_nueva())
    cartera = estado["carteras"]["rapida"]

    dia = estado.get("rapida_dia") or {}
    if dia.get("fecha") != hoy:
        alto, bajo = rango_apertura(apertura)
        dia = {"fecha": hoy, "alto": round(alto, 2), "bajo": round(bajo, 2), "entro": False}
        if not estado.get("inicio_rapida"):
            estado["inicio_rapida"] = hoy

    precio = precio_actual()
    minutos = (cierre - momento).total_seconds() / 60
    quiere = E.decidir_rapida(cartera["acciones"] > 0, dia["entro"], precio, dia["alto"], dia["bajo"], minutos)
    accion = E.aplicar(cartera, quiere, precio)
    if accion:
        if accion == "COMPRA":
            dia["entro"] = True
        estado["operaciones"].append({"fecha": "%s %s" % (hoy, momento.strftime("%H:%M")), "estrategia": "rapida",
                                      "accion": accion, "precio": round(precio, 2)})
        estado["operaciones"] = estado["operaciones"][-300:]
    dia["ultimo_precio"] = round(precio, 2)
    dia["ultima_hora"] = momento.strftime("%H:%M")
    estado["rapida_dia"] = dia
    guardar_json(CARPETA / "estado.json", estado)

    real = leer_json(CARPETA / "config.json", {}).get("estrategia_real") or None
    escribir_resultados(estado, estado["ultimo_ind"], estado["ultima_fecha"],
                        real if real in E.ESTRATEGIAS and real != "rapida" else None,
                        estado.get("ultima_cuenta"), [], resumen_github=False)
    print("%s · SPY %.2f · rango %.2f-%.2f · %s%s" % (
        dia["ultima_hora"], precio, dia["bajo"], dia["alto"],
        "Dentro" if cartera["acciones"] > 0 else "Fuera", (" · " + accion) if accion else ""))
    if momento >= cierre:
        return TERMINO_HOY
    return OPERO if accion else REVISO


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "rapida":
        sys.exit(main_rapida())
    else:
        main()
