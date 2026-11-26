# Bot de trading de práctica (SPY)

Bot de **paper trading** (solo práctica, nunca dinero real) con la cuenta de Alpaca "Bot 200".
Corre solo con GitHub Actions: las 4 estrategias lentas una vez al día después del cierre, y la rápida
cada 15 minutos mientras la bolsa está abierta.

**Resultados del día:** [RESULTADOS.md](RESULTADOS.md) (se ve bien en la app de GitHub del iPhone).

## Las 5 estrategias (cada una con $200 virtuales)

| Clave | Qué hace |
|---|---|
| `comprar_y_mantener` | Compra SPY el primer día y no vende nunca. Es la vara para medir a las demás. |
| `tendencia` | Tiene SPY mientras el cierre esté sobre el promedio de 200 días. |
| `cruce_dorado` | Tiene SPY mientras el promedio de 50 días esté sobre el de 200. |
| `comprar_caidas` | Compra si RSI-2 < 10 y el cierre está sobre el promedio de 200 días; vende cuando cierra sobre el promedio de 5 días. |
| `rapida` | ⚡ Revisa SPY cada 15 minutos con la bolsa abierta. Compra si pasa del máximo de los primeros 30 minutos; vende si baja del mínimo de esos 30 minutos o 15 minutos antes del cierre. Una compra por día y nunca duerme con SPY. **Solo virtual.** |

Las carteras virtuales compran y venden al precio de cierre. La cuenta de Alpaca, si se activa,
recibe la orden al día siguiente en la apertura, así que su resultado será un poco distinto.

## Elegir la estrategia que manda órdenes de práctica a Alpaca

En `config.json`, cambiar `null` por la clave entre comillas, por ejemplo:

```json
{
  "estrategia_real": "tendencia"
}
```

Con `null` el bot solo mira la cuenta y no envía órdenes. La `rapida` no se puede elegir: comprar y vender
el mismo día puede bloquear la cuenta por la regla de day trading (PDT).

## Seguridad

- La dirección de Alpaca está fija en la de práctica (`paper-api.alpaca.markets`).
- Solo opera si las claves son de la cuenta `PA35KLRFN`.
- Nunca compra por más de $200 en total, aunque la cuenta tenga más efectivo.
- Las claves viven solo en GitHub Secrets: `ALPACA_API_KEY_ID` y `ALPACA_API_SECRET_KEY`.
- Antes de cada corrida se ejecutan las pruebas (`prueba.py`); si una falla, el bot no corre.

## Archivos

- `bot.py`: el programa diario.
- `estrategias.py`: las reglas de las 4 estrategias.
- `prueba.py`: pruebas con un Alpaca falso (sin internet ni claves).
- `estado.json`, `historial.csv`, `RESULTADOS.md`: los escribe el bot cada día.
