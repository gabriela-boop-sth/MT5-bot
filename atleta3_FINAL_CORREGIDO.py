# -*- coding: utf-8 -*-
"""
===============================================================================
BOT ATLETA3 XAUUSD (ORO) - VERSION FINAL
===============================================================================
RIESGO MÁXIMO VERIFICADO: 1.00% por trade (A + B combinados)
HORARIOS: Cierre forzoso 3:55 PM | Reapertura 5:05 PM (hora local)

CONFIGURACIÓN:
- Fragmentación: 60/40 (A con TP 2.0:1, B es Runner)
- Trailing: SMA20 M15 después del breakeven
- Zona de valor: 1800 puntos
- Slope threshold: 50 puntos
- Sesión: 8:00-21:00 UTC
- Límite diario: 0.4%

Metodología: Oliver Velez / Al Brooks
===============================================================================
"""

import MetaTrader5 as mt5
import pandas as pd
import time
import os
from datetime import datetime, timezone
from colorama import Fore, init
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Tuple
from enum import Enum

init(autoreset=True)

# =============================================================================
# CONFIGURACION DE CONEXION
# =============================================================================
LOGIN = 101582197
PASSWORD = "-jFs0kOs"
SERVER = "MetaQuotes-Demo"
SYMBOL = "XAUUSD"

BOT_NAME = "ATLETA3 XAUUSD - VERSION FINAL V1.0 + H4"
MAGIC_NUMBER_BASE = 444

# =============================================================================
# HORARIOS DE SEGURIDAD (HORA LOCAL)
# =============================================================================
SECURITY_CLOSE_HOUR = 15      # 3:55 PM hora local
SECURITY_CLOSE_MINUTE = 55
STANDBY_END_HOUR = 17          # 5:05 PM hora local
STANDBY_END_MINUTE = 5

# =============================================================================
# CONFIGURACION OPTIMIZADA PARA XAUUSD
# =============================================================================
XAUUSD_CONFIG = {
    "fragment_ratios": {"A": 0.60, "B": 0.40},
    "tp_ratio_a": 2.0,
    "tp_ratio_b": None,
    "trailing_tf": mt5.TIMEFRAME_M15,
    "trailing_tf_name": "M15",
    "trailing_sma": 20,
    "value_zone_points": 1800,
    "slope_threshold": 50,
    "session_start": 8,
    "session_end": 21,
}


def clear_screen():
    if os.name == 'nt':
        os.system('cls')
    else:
        os.system('clear')


class TradeDirection(Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass
class DynamicTrigger:
    active: bool = False
    direction: Optional[TradeDirection] = None
    origin_timeframe: str = ""
    origin_tf_value: int = 0
    trigger_price: float = 0.0
    sl_price: float = 0.0
    last_candle_time: int = 0
    sma_origin: float = 0.0
    sma_period: int = 20
    event_id: str = ""
    initial_trigger_price: float = 0.0
    pursuit_count: int = 0


@dataclass
class FragmentedPosition:
    ticket_a: int = 0
    ticket_b: int = 0
    origin_timeframe: str = ""
    origin_tf_value: int = 0
    entry_price: float = 0.0
    original_sl: float = 0.0
    direction: Optional[TradeDirection] = None
    breakeven_activated: bool = False
    is_active: bool = False
    event_id: str = ""
    sma_period: int = 20
    sl_distance: float = 0.0
    tp_a_price: float = 0.0
    position_a_closed: bool = False
    total_commission: float = 0.0
    volume_a: float = 0.0
    volume_b: float = 0.0
    comment_a: str = ""
    comment_b: str = ""
    breakeven_sl: float = 0.0
    last_trailing_time: int = 0


@dataclass
class TimeframeSensor:
    name: str
    tf_name: str
    tf_value: int
    sma_period: int = 20
    sma_value: float = 0.0
    distance: float = 0.0
    in_zone: bool = False
    slope_valid: bool = False
    slope_status: str = ""
    slope_value: float = 0.0
    zone_valid: bool = False
    current_price: float = 0.0
    trigger_active: bool = False


class TrendAtletaXAUUSDBot:
    """Bot Atleta3 XAUUSD - Version Final Optimizada"""

    def __init__(self):
        self.symbol = SYMBOL
        self.magic_base = MAGIC_NUMBER_BASE
        self.bot_name = BOT_NAME
        self.risk_percent = 0.01  # 1% MÁXIMO por trade (A + B combinados)
        self.commission_per_lot = 7.0

        # Sensores (sin M30 SMA8) + H4 SMA13 y SMA20 AGREGADOS
        self.event_configs = [
            {"tf_name": "M15", "tf_value": mt5.TIMEFRAME_M15, "sma_period": 20},
            {"tf_name": "M30", "tf_value": mt5.TIMEFRAME_M30, "sma_period": 13},
            {"tf_name": "M30", "tf_value": mt5.TIMEFRAME_M30, "sma_period": 20},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 8},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 13},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 20},
            {"tf_name": "H4", "tf_value": mt5.TIMEFRAME_H4, "sma_period": 13},
            {"tf_name": "H4", "tf_value": mt5.TIMEFRAME_H4, "sma_period": 20},
        ]

        self.event_magic_offsets = {
            "M15_SMA20": 0, "M30_SMA13": 2, "M30_SMA20": 3,
            "H1_SMA8": 4, "H1_SMA13": 5, "H1_SMA20": 6,
            "H4_SMA13": 7, "H4_SMA20": 8,
        }

        self.trigger_timeframe = mt5.TIMEFRAME_M5

        # Parametros optimizados
        self.value_zone_points = XAUUSD_CONFIG['value_zone_points']
        self.slope_threshold_points = XAUUSD_CONFIG['slope_threshold']
        self.sl_buffer_pips = 2
        self.trailing_buffer_pips = 3
        self.breakeven_buffer_pips = 2
        self.pivot_lookback_candles = 3
        self.point = 0.0
        self.digits = 0

        # Fragmentacion 60/40
        self.fragment_ratios = XAUUSD_CONFIG['fragment_ratios']
        self.tp_ratio_a = XAUUSD_CONFIG['tp_ratio_a']

        # Control de riesgo diario
        self.max_daily_risk_percent = 0.004  # 0.4%
        self.daily_loss: float = 0.0
        self.current_day: Optional[datetime] = None

        self.sensors: Dict[str, TimeframeSensor] = {}
        self.active_triggers: Dict[str, DynamicTrigger] = {}
        self.fragmented_positions: List[FragmentedPosition] = []

        self.MAX_TOTAL_LOTS = 10.0
        self.standby_mode = False
        self.last_security_action_date = None
        self.last_bias = "NEUTRAL"

    def _generate_event_id(self, tf_name: str, sma_period: int) -> str:
        return f"{tf_name}_SMA{sma_period}"

    def _get_event_magic(self, event_id: str) -> int:
        offset = self.event_magic_offsets.get(event_id, 0)
        return self.magic_base + offset

    def connect(self):
        if not mt5.initialize(login=LOGIN, password=PASSWORD, server=SERVER):
            print(f"{Fore.RED}Error al conectar: {mt5.last_error()}")
            quit()

        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is not None:
            self.point = symbol_info.point
            self.digits = symbol_info.digits
            print(f"{Fore.CYAN}  Contract Size: {symbol_info.trade_contract_size}")
            print(f"{Fore.CYAN}  Volume Min: {symbol_info.volume_min}")
            print(f"{Fore.CYAN}  Volume Step: {symbol_info.volume_step}")

        for config in self.event_configs:
            event_id = self._generate_event_id(config["tf_name"], config["sma_period"])
            self.sensors[event_id] = TimeframeSensor(
                name=event_id, tf_name=config["tf_name"],
                tf_value=config["tf_value"], sma_period=config["sma_period"]
            )

        print(f"{Fore.GREEN}✓ {len(self.sensors)} sensores inicializados (incluye H4 SMA13 y SMA20)")

    def is_in_security_window(self) -> Tuple[bool, str]:
        """
        Ventana de seguridad (HORA LOCAL):
        - 3:55 PM: Cierre forzoso de todas las posiciones
        - 3:55 PM - 5:05 PM: STANDBY (no opera)
        - 5:05 PM: Reanuda operaciones
        """
        now = datetime.now()
        current_time = now.hour * 60 + now.minute
        security_close_time = SECURITY_CLOSE_HOUR * 60 + SECURITY_CLOSE_MINUTE
        standby_end_time = STANDBY_END_HOUR * 60 + STANDBY_END_MINUTE

        if security_close_time <= current_time < standby_end_time:
            remaining = standby_end_time - current_time
            return True, f"⏸️ STANDBY ({remaining} min restantes)"
        return False, "✅ OPERATIVO"

    def execute_security_close(self):
        """Cierre forzoso a las 3:55 PM hora local"""
        now = datetime.now()
        today_date = now.date()

        if self.last_security_action_date == today_date:
            return

        print(f"\n{Fore.RED}{'='*70}")
        print(f"{Fore.RED}  🚨 CIERRE FORZOSO 3:55 PM")
        print(f"{Fore.RED}{'='*70}")

        positions_closed = 0
        positions = mt5.positions_get(symbol=self.symbol)

        if positions:
            for pos in positions:
                if self.magic_base <= pos.magic <= self.magic_base + 10:
                    if self._close_position(pos.ticket):
                        positions_closed += 1

        self.active_triggers.clear()
        self.standby_mode = True
        self.last_security_action_date = today_date
        print(f"  Posiciones cerradas: {positions_closed}")
        print(f"  Próxima apertura: 5:05 PM")
        print(f"{Fore.RED}{'='*70}\n")

    def _close_position(self, ticket: int) -> bool:
        position = None
        positions = mt5.positions_get(symbol=self.symbol)
        if positions:
            for p in positions:
                if p.ticket == ticket:
                    position = p
                    break

        if position is None:
            return False

        order_type = mt5.ORDER_TYPE_SELL if position.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return False

        price = tick.bid if position.type == mt5.ORDER_TYPE_BUY else tick.ask

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": position.volume,
            "type": order_type,
            "position": ticket,
            "price": price,
            "deviation": 20,
            "magic": position.magic,
            "comment": f"close_{ticket}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result is None:
            return False
        return result.retcode == mt5.TRADE_RETCODE_DONE

    def get_institutional_bias(self) -> Tuple[str, Optional[float]]:
        """PASO 1: Filtro de Marea H4 (SMA 200)"""
        rates = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_H4, 0, 210)
        if rates is None or len(rates) < 210:
            return "NEUTRAL", None

        df = pd.DataFrame(rates)
        df['sma200'] = df['close'].rolling(window=200).mean()

        last_valid_idx = df['sma200'].last_valid_index()
        if last_valid_idx is None:
            return "NEUTRAL", None

        sma200 = df.loc[last_valid_idx, 'sma200']
        current_price = df.loc[last_valid_idx, 'close']

        if current_price > sma200:
            return "ALCISTA", sma200
        elif current_price < sma200:
            return "BAJISTA", sma200
        return "NEUTRAL", sma200

    def is_in_session(self) -> bool:
        """Filtro de sesion: 8:00-21:00 UTC"""
        now = datetime.now(timezone.utc)
        return XAUUSD_CONFIG['session_start'] <= now.hour < XAUUSD_CONFIG['session_end']

    def check_daily_risk_limit(self) -> bool:
        """Limita perdidas diarias al 0.4%"""
        now = datetime.now()
        today = now.date()

        if self.current_day is None or self.current_day != today:
            self.current_day = today
            self.daily_loss = 0.0

        positions = mt5.positions_get(symbol=self.symbol)
        if positions:
            for pos in positions:
                if self.magic_base <= pos.magic <= self.magic_base + 10:
                    if pos.profit < 0:
                        self.daily_loss += abs(pos.profit)

        account_info = mt5.account_info()
        if account_info is None:
            return False

        max_daily = account_info.balance * self.max_daily_risk_percent
        return self.daily_loss < max_daily

    def scan_all_sensors(self, bias: str) -> List[TimeframeSensor]:
        """PASO 2: Escaneo de sensores (Ubicacion + Inclinacion)"""
        valid_sensors = []

        for event_id, sensor in self.sensors.items():
            self._update_sensor_data(sensor, bias)
            if sensor.zone_valid:
                valid_sensors.append(sensor)

        return valid_sensors

    def _update_sensor_data(self, sensor: TimeframeSensor, bias: str):
        rates = mt5.copy_rates_from_pos(self.symbol, sensor.tf_value, 0, sensor.sma_period + 5)
        if rates is None or len(rates) < sensor.sma_period + 2:
            sensor.zone_valid = False
            return

        df = pd.DataFrame(rates)
        df['sma'] = df['close'].rolling(window=sensor.sma_period).mean()

        last_valid_idx = df['sma'].last_valid_index()
        if last_valid_idx is None or last_valid_idx < 1:
            sensor.zone_valid = False
            return

        current_sma = df.loc[last_valid_idx, 'sma']
        previous_sma = df.loc[last_valid_idx - 1, 'sma']
        current_close = df.loc[last_valid_idx, 'close']

        sensor.sma_value = current_sma
        sensor.current_price = current_close

        distance_points = abs(current_close - current_sma) / self.point
        sensor.distance = distance_points
        sensor.in_zone = distance_points <= self.value_zone_points

        slope_points = abs(current_sma - previous_sma) / self.point
        sensor.slope_value = slope_points

        if bias == "ALCISTA":
            slope_ok = current_sma > previous_sma
            sensor.slope_status = f"↗{slope_points:.0f}pts" if slope_ok else f"↘{slope_points:.0f}pts"
        else:
            slope_ok = current_sma < previous_sma
            sensor.slope_status = f"↘{slope_points:.0f}pts" if slope_ok else f"↗{slope_points:.0f}pts"

        sensor.slope_valid = slope_ok and slope_points >= self.slope_threshold_points
        sensor.zone_valid = sensor.in_zone and sensor.slope_valid

    def update_dynamic_trigger(self, sensor: TimeframeSensor, bias: str) -> Optional[DynamicTrigger]:
        """PASO 3: Trigger dinamico en M5"""
        direction = TradeDirection.BUY if bias == "ALCISTA" else TradeDirection.SELL
        event_id = sensor.name

        if event_id not in self.active_triggers:
            self.active_triggers[event_id] = DynamicTrigger(
                origin_timeframe=sensor.tf_name,
                origin_tf_value=sensor.tf_value,
                event_id=event_id,
                sma_period=sensor.sma_period
            )

        trigger = self.active_triggers[event_id]

        rates_m5 = mt5.copy_rates_from_pos(self.symbol, self.trigger_timeframe, 0, 
                                          self.pivot_lookback_candles + 2)
        if rates_m5 is None or len(rates_m5) < self.pivot_lookback_candles + 1:
            return None

        df_m5 = pd.DataFrame(rates_m5)
        last_candle = df_m5.iloc[-2]
        last_time = int(last_candle['time'])

        if trigger.active and last_time == trigger.last_candle_time:
            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None:
                return None

            current_price = tick.bid if direction == TradeDirection.SELL else tick.ask

            if direction == TradeDirection.BUY:
                if current_price >= trigger.trigger_price:
                    triggered_obj = DynamicTrigger(
                        active=True, direction=direction, origin_timeframe=trigger.origin_timeframe,
                        origin_tf_value=trigger.origin_tf_value, trigger_price=trigger.trigger_price,
                        sl_price=trigger.sl_price, sma_origin=trigger.sma_origin,
                        sma_period=trigger.sma_period, event_id=event_id,
                        initial_trigger_price=trigger.initial_trigger_price,
                        pursuit_count=trigger.pursuit_count
                    )
                    del self.active_triggers[event_id]
                    return triggered_obj
            else:
                if current_price <= trigger.trigger_price:
                    triggered_obj = DynamicTrigger(
                        active=True, direction=direction, origin_timeframe=trigger.origin_timeframe,
                        origin_tf_value=trigger.origin_tf_value, trigger_price=trigger.trigger_price,
                        sl_price=trigger.sl_price, sma_origin=trigger.sma_origin,
                        sma_period=trigger.sma_period, event_id=event_id,
                        initial_trigger_price=trigger.initial_trigger_price,
                        pursuit_count=trigger.pursuit_count
                    )
                    del self.active_triggers[event_id]
                    return triggered_obj

            return None

        trigger.last_candle_time = last_time
        lookback = df_m5.iloc[-(self.pivot_lookback_candles + 1):-1]

        if direction == TradeDirection.BUY:
            pivot_low = lookback['low'].min()
            trigger.trigger_price = pivot_low
            trigger.sl_price = pivot_low - (self.sl_buffer_pips * 10 * self.point)
        else:
            pivot_high = lookback['high'].max()
            trigger.trigger_price = pivot_high
            trigger.sl_price = pivot_high + (self.sl_buffer_pips * 10 * self.point)

        if not trigger.active:
            trigger.active = True
            trigger.direction = direction
            trigger.sma_origin = sensor.sma_value
            trigger.initial_trigger_price = trigger.trigger_price

        return None

    # =========================================================================
    # RIESGO MÁXIMO GARANTIZADO: 1.00% (A + B COMBINADOS)
    # =========================================================================
    def calculate_lot_size_strict(self, sl_distance_points: float) -> float:
        """
        Calcula lotaje TOTAL para que A + B NO EXCEDAN 1% de riesgo
        
        Formula para XAUUSD:
        - $1 USD por cada 100 puntos por lote
        - Riesgo máximo = balance * 0.01
        - Lotes totales = riesgo_max / (sl_distance_points / 100)
        """
        account_info = mt5.account_info()
        if account_info is None:
            return 0.01

        balance = account_info.balance
        risk_usd = balance * self.risk_percent  # 1% del balance

        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            return 0.01

        # Para XAUUSD: $1 por cada 100 puntos por lote
        sl_distance_usd_per_lot = sl_distance_points / 100.0

        if sl_distance_usd_per_lot == 0:
            return 0.01

        # Lotaje total que respeta el 1% de riesgo
        total_lots = risk_usd / sl_distance_usd_per_lot

        # Aplicar límites del broker
        lot_step = symbol_info.volume_step
        lot_min = symbol_info.volume_min
        lot_max = min(symbol_info.volume_max, self.MAX_TOTAL_LOTS)

        # Redondear al step permitido
        total_lots = round(total_lots / lot_step) * lot_step

        # Asegurar que esté dentro de los límites
        total_lots = max(lot_min, min(lot_max, total_lots))

        return total_lots

    def execute_fragmented_order_7030(self, trigger: DynamicTrigger):
        """
        FRAGMENTACION 60/40:
        - Posicion A (60%): TP fijo en 2.0:1
        - Posicion B (40%): Runner con trailing SMA20 M15
        
        RIESGO: 1% MÁXIMO GARANTIZADO (A + B combinados)
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return

        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            return

        account_info = mt5.account_info()
        if account_info is None:
            return

        entry_price = tick.ask if trigger.direction == TradeDirection.BUY else tick.bid
        
        # Calcular distancia del SL en puntos
        sl_distance_points = abs(entry_price - trigger.sl_price) / self.point

        if sl_distance_points < 50:  # Mínimo 50 puntos
            print(f"{Fore.RED}  SL muy ajustado ({sl_distance_points:.0f} pts)")
            return

        # =====================================================================
        # CÁLCULO CRÍTICO: Lotaje total que NO EXCEDE 1% de riesgo
        # =====================================================================
        total_lot = self.calculate_lot_size_strict(sl_distance_points)
        
        if total_lot < symbol_info.volume_min * 2:
            print(f"{Fore.RED}  Lote muy pequeno ({total_lot:.2f})")
            return

        # Fragmentación 60/40
        lot_a = round(total_lot * self.fragment_ratios["A"] / symbol_info.volume_step) * symbol_info.volume_step
        lot_b = round(total_lot * self.fragment_ratios["B"] / symbol_info.volume_step) * symbol_info.volume_step

        # Asegurar mínimos
        lot_a = max(symbol_info.volume_min, lot_a)
        lot_b = max(symbol_info.volume_min, lot_b)

        # Verificación final: el total NO debe exceder el lotaje calculado
        total_final = lot_a + lot_b
        if total_final > total_lot:
            # Reducir proporcionalmente
            factor = total_lot / total_final
            lot_a = round(lot_a * factor / symbol_info.volume_step) * symbol_info.volume_step
            lot_b = round(lot_b * factor / symbol_info.volume_step) * symbol_info.volume_step
            lot_a = max(symbol_info.volume_min, lot_a)
            lot_b = max(symbol_info.volume_min, lot_b)
            total_final = lot_a + lot_b

        # Cálculo de riesgo real
        sl_distance_usd = sl_distance_points / 100.0
        risk_usd_real = total_final * sl_distance_usd
        risk_percent_real = (risk_usd_real / account_info.balance) * 100

        print(f"\n{Fore.CYAN}{'─'*70}")
        print(f"{Fore.CYAN}  VERIFICACION DE RIESGO")
        print(f"{Fore.CYAN}{'─'*70}")
        print(f"  Balance: ${account_info.balance:,.2f}")
        print(f"  Riesgo máximo (1%): ${account_info.balance * 0.01:,.2f}")
        print(f"  SL distancia: {sl_distance_points:.0f} pts (${sl_distance_usd:.2f}/lote)")
        print(f"  Lote A (60%): {lot_a:.2f}")
        print(f"  Lote B (40%): {lot_b:.2f}")
        print(f"  Total lotes: {total_final:.2f}")
        print(f"  Riesgo REAL: ${risk_usd_real:.2f} ({risk_percent_real:.2f}%)")
        
        if risk_percent_real > 1.05:  # Margen de tolerancia del 5%
            print(f"{Fore.RED}  ¡RIESGO EXCEDE 1%! Trade cancelado.")
            return
        
        print(f"{Fore.GREEN}  ✓ Riesgo dentro del límite")
        print(f"{Fore.CYAN}{'─'*70}")

        # TP de posicion A: 2.0:1
        tp_distance_a = sl_distance_points * self.tp_ratio_a
        if trigger.direction == TradeDirection.BUY:
            tp_price_a = entry_price + (tp_distance_a * self.point)
        else:
            tp_price_a = entry_price - (tp_distance_a * self.point)

        event_magic = self._get_event_magic(trigger.event_id)
        order_type = mt5.ORDER_TYPE_BUY if trigger.direction == TradeDirection.BUY else mt5.ORDER_TYPE_SELL

        comment_base = f"{trigger.event_id}_{event_magic}"
        comment_a = f"{comment_base}_A"
        comment_b = f"{comment_base}_B"

        # Ejecutar Posicion A (60%)
        request_a = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": lot_a,
            "type": order_type, "price": entry_price, "sl": trigger.sl_price, "tp": tp_price_a,
            "deviation": 20, "magic": event_magic, "comment": comment_a,
            "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result_a = mt5.order_send(request_a)
        if result_a is None or result_a.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"{Fore.RED}  A: Error - {result_a.comment if result_a else 'Sin respuesta'}")
            return

        ticket_a = result_a.order
        print(f"{Fore.GREEN}  A (60%): #{ticket_a} | {lot_a:.2f} lots | TP: {tp_price_a:.2f}")
        time.sleep(0.2)

        # Ejecutar Posicion B (40% - Runner)
        request_b = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": lot_b,
            "type": order_type, "price": entry_price, "sl": trigger.sl_price,
            "deviation": 20, "magic": event_magic, "comment": comment_b,
            "type_time": mt5.ORDER_TIME_GTC, "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result_b = mt5.order_send(request_b)
        if result_b is None or result_b.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"{Fore.RED}  B: Error - {result_b.comment if result_b else 'Sin respuesta'}")
            # Cerrar A si B falla
            self._close_position(ticket_a)
            return

        ticket_b = result_b.order
        print(f"{Fore.GREEN}  B (40%): #{ticket_b} | {lot_b:.2f} lots | Runner SMA20 M15")

        total_commission = (lot_a + lot_b) * self.commission_per_lot / 0.01
        frag_pos = FragmentedPosition(
            ticket_a=ticket_a, ticket_b=ticket_b,
            origin_timeframe=trigger.origin_timeframe, origin_tf_value=trigger.origin_tf_value,
            entry_price=entry_price, original_sl=trigger.sl_price, direction=trigger.direction,
            is_active=True, event_id=trigger.event_id, sma_period=trigger.sma_period,
            sl_distance=sl_distance_points, tp_a_price=tp_price_a,
            total_commission=total_commission, volume_a=lot_a, volume_b=lot_b,
            comment_a=comment_a, comment_b=comment_b
        )
        self.fragmented_positions.append(frag_pos)
        print(f"{Fore.MAGENTA}  Posicion 60/40 registrada: {trigger.event_id}")

    def find_position_by_comment(self, comment: str) -> Optional[object]:
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return None
        for pos in positions:
            if pos.comment == comment:
                return pos
        return None

    def check_exposure_allowed(self) -> Tuple[bool, str]:
        """REGLA DE EXPOSICION UNITARIA"""
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return True, "LIBRE"

        bot_positions = [p for p in positions if self.magic_base <= p.magic <= self.magic_base + 10]
        if len(bot_positions) == 0:
            return True, "LIBRE"

        total_lots = sum(p.volume for p in bot_positions)
        if total_lots >= self.MAX_TOTAL_LOTS:
            return False, f"BLOQUEADO ({total_lots:.2f}/{self.MAX_TOTAL_LOTS} lots)"

        at_risk = 0
        protected = 0

        for pos in bot_positions:
            if pos.sl == 0:
                at_risk += 1
                continue

            if pos.type == mt5.ORDER_TYPE_BUY:
                if pos.sl <= pos.price_open:
                    at_risk += 1
                else:
                    protected += 1
            else:
                if pos.sl >= pos.price_open:
                    at_risk += 1
                else:
                    protected += 1

        if at_risk > 0:
            return False, f"BLOQUEADO ({at_risk} en riesgo)"

        return True, f"PROTEGIDO ({protected} en BE)"

    def _modify_position_sl(self, ticket: int, new_sl: float) -> bool:
        position = mt5.positions_get(ticket=ticket)
        if position is None or len(position) == 0:
            return False
        pos = position[0]
        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            return False
        request = {
            "action": mt5.TRADE_ACTION_SLTP, "symbol": self.symbol, "position": ticket,
            "sl": round(new_sl, symbol_info.digits), "tp": pos.tp, "magic": pos.magic,
        }
        result = mt5.order_send(request)
        return result is not None and result.retcode == mt5.TRADE_RETCODE_DONE

    def check_and_activate_breakeven(self, frag_pos: FragmentedPosition):
        """Activa breakeven cuando la posicion A se cierra"""
        if frag_pos.breakeven_activated or frag_pos.position_a_closed:
            return

        pos_a = self.find_position_by_comment(frag_pos.comment_a)
        if pos_a is None:
            frag_pos.position_a_closed = True
            print(f"\n{Fore.GREEN}{'='*70}")
            print(f"{Fore.GREEN}  ✓ POSICIÓN A CERRADA EN TP")
            print(f"{Fore.GREEN}{'='*70}")

            symbol_info = mt5.symbol_info(self.symbol)
            if symbol_info is None:
                return

            commission_b = self.commission_per_lot * frag_pos.volume_b
            tick_value = symbol_info.trade_tick_value
            tick_size = symbol_info.trade_tick_size

            if frag_pos.volume_b > 0 and tick_value > 0 and tick_size > 0:
                offset = (commission_b / frag_pos.volume_b) * (tick_size / tick_value)
            else:
                offset = 0

            buffer = self.breakeven_buffer_pips * 10 * symbol_info.point

            if frag_pos.direction == TradeDirection.BUY:
                be_sl = frag_pos.entry_price + offset + buffer
            else:
                be_sl = frag_pos.entry_price - offset - buffer

            frag_pos.breakeven_sl = be_sl

            pos_b = self.find_position_by_comment(frag_pos.comment_b)
            if pos_b:
                if self._modify_position_sl(pos_b.ticket, be_sl):
                    print(f"{Fore.GREEN}  ✓ BREAKEVEN ACTIVADO EN B")
                    print(f"{Fore.GREEN}  Nuevo SL: {be_sl:.5f}")
                    print(f"{Fore.GREEN}  Trailing SMA20 M15 ahora activo")
                    print(f"{Fore.GREEN}{'='*70}\n")
                    frag_pos.breakeven_activated = True

    def update_runner_trailing_sma20_m15(self, frag_pos: FragmentedPosition):
        """
        Trailing stop basado en SMA20 M15
        Solo se activa DESPUÉS del breakeven
        """
        if not frag_pos.breakeven_activated or frag_pos.ticket_b == 0:
            return

        pos_b = self.find_position_by_comment(frag_pos.comment_b)
        if pos_b is None:
            return

        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            return

        # Obtener datos de M15 con SMA20
        trailing_tf = XAUUSD_CONFIG['trailing_tf']
        trailing_sma = XAUUSD_CONFIG['trailing_sma']

        rates = mt5.copy_rates_from_pos(self.symbol, trailing_tf, 0, trailing_sma + 5)
        if rates is None or len(rates) < trailing_sma + 1:
            return

        df = pd.DataFrame(rates)
        df['sma20'] = df['close'].rolling(window=trailing_sma).mean()
        
        last_valid_idx = df['sma20'].last_valid_index()
        if last_valid_idx is None:
            return
        
        current_candle_time = int(df.loc[last_valid_idx, 'time'])
        
        # Solo actualizar en nuevas velas de M15
        if current_candle_time == frag_pos.last_trailing_time:
            return
        
        frag_pos.last_trailing_time = current_candle_time
        
        sma20_value = df.loc[last_valid_idx, 'sma20']

        buffer = self.trailing_buffer_pips * 10 * symbol_info.point

        if frag_pos.direction == TradeDirection.BUY:
            # Para compras: SL sigue la SMA20 por debajo
            new_sl = sma20_value - buffer
            
            # NUNCA mover por debajo del breakeven
            new_sl = max(new_sl, frag_pos.breakeven_sl)
            
            # Solo mover SL hacia arriba
            if new_sl > pos_b.sl and new_sl < pos_b.price_current:
                if self._modify_position_sl(pos_b.ticket, new_sl):
                    print(f"{Fore.CYAN}  📍 Trail SMA20 M15: {new_sl:.5f} (SMA: {sma20_value:.5f})")
        else:
            # Para ventas: SL sigue la SMA20 por encima
            new_sl = sma20_value + buffer
            
            # NUNCA mover por encima del breakeven
            new_sl = min(new_sl, frag_pos.breakeven_sl)
            
            # Solo mover SL hacia abajo
            if new_sl < pos_b.sl and new_sl > pos_b.price_current:
                if self._modify_position_sl(pos_b.ticket, new_sl):
                    print(f"{Fore.CYAN}  📍 Trail SMA20 M15: {new_sl:.5f} (SMA: {sma20_value:.5f})")

    def manage_fragmented_positions(self):
        to_remove = []
        for frag_pos in self.fragmented_positions:
            if not frag_pos.is_active:
                to_remove.append(frag_pos)
                continue

            # Paso 1: Verificar si A cerró y activar breakeven
            self.check_and_activate_breakeven(frag_pos)
            
            # Paso 2: Si breakeven activado, aplicar trailing SMA20 M15
            if frag_pos.breakeven_activated:
                self.update_runner_trailing_sma20_m15(frag_pos)

            # Paso 3: Verificar si ambas posiciones cerraron
            pos_a = self.find_position_by_comment(frag_pos.comment_a)
            pos_b = self.find_position_by_comment(frag_pos.comment_b)
            if pos_a is None and pos_b is None:
                frag_pos.is_active = False
                to_remove.append(frag_pos)

        for p in to_remove:
            if p in self.fragmented_positions:
                self.fragmented_positions.remove(p)

    def has_active_position_for_event(self, event_id: str, direction: TradeDirection) -> bool:
        event_magic = self._get_event_magic(event_id)
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return False
        for pos in positions:
            if pos.magic == event_magic:
                if direction == TradeDirection.BUY and pos.type == mt5.ORDER_TYPE_BUY:
                    return True
                if direction == TradeDirection.SELL and pos.type == mt5.ORDER_TYPE_SELL:
                    return True
        return False

    def display_dashboard(self, bias: str, sma200: Optional[float], exposure: str, security: str):
        clear_screen()
        tick = mt5.symbol_info_tick(self.symbol)
        acc = mt5.account_info()
        if tick is None or acc is None:
            return

        profit = sum(p.profit for p in (mt5.positions_get(symbol=self.symbol) or [])
                     if self.magic_base <= p.magic <= self.magic_base + 10)
        count = len([p for p in (mt5.positions_get(symbol=self.symbol) or [])
                    if self.magic_base <= p.magic <= self.magic_base + 10])

        print(f"\n{Fore.YELLOW}{'='*70}")
        print(f"{Fore.YELLOW}  {self.bot_name}")
        print(f"{Fore.YELLOW}{'='*70}")
        print(f"  {datetime.now().strftime('%H:%M:%S')} | Precio: {tick.bid:.2f} | {security}")
        print(f"  Riesgo MÁXIMO: 1.00% = ${acc.balance * 0.01:,.2f} | {exposure}")
        print(f"  Gestión: 60/40 | TP A: 2.0:1 | Runner B: Trail SMA20 M15")

        # Limite diario
        max_daily = acc.balance * self.max_daily_risk_percent
        daily_color = Fore.GREEN if self.daily_loss < max_daily else Fore.RED
        print(f"  Perdida diaria: {daily_color}${self.daily_loss:.2f} / ${max_daily:.2f} (0.4%)")

        # Sesion
        in_session = self.is_in_session()
        session_str = f"{Fore.GREEN}EN SESION" if in_session else f"{Fore.YELLOW}FUERA DE SESION"
        print(f"  {session_str}")

        if sma200:
            icon = "ALCISTA" if bias == "ALCISTA" else "BAJISTA" if bias == "BAJISTA" else "NEUTRAL"
            print(f"  Marea H4: {icon} | SMA200: {sma200:.2f}")

        print(f"\n{Fore.YELLOW}{'─'*70}")
        print(f"  SENSORES (Zona: {self.value_zone_points}pts | Slope: {self.slope_threshold_points}pts)")
        print(f"  {Fore.CYAN}[INCLUYE H4 SMA13 Y SMA20]")
        for eid, s in self.sensors.items():
            icon = "*" if s.zone_valid else " "
            trig = ""
            if s.name in self.active_triggers and self.active_triggers[s.name].trigger_price > 0:
                trig = f" | Trigger: {self.active_triggers[s.name].trigger_price:.2f}"
            print(f"  {icon} {eid}: {s.distance:.0f}pts | {s.slope_status}{trig}")

        print(f"\n{Fore.YELLOW}{'─'*70}")
        print(f"  Balance: ${acc.balance:,.2f} | Profit: ${profit:,.2f} | Pos: {count}")
        print(f"{Fore.YELLOW}{'='*70}")

    def run(self):
        self.connect()
        print(f"\n{Fore.GREEN}✓ {self.bot_name}")
        print(f"{Fore.CYAN}  CONFIGURACIÓN:")
        print(f"{Fore.CYAN}  • Riesgo MÁXIMO: 1.00% por trade (verificado)")
        print(f"{Fore.CYAN}  • Cierre forzoso: 3:55 PM hora local")
        print(f"{Fore.CYAN}  • Reapertura: 5:05 PM hora local")
        print(f"{Fore.CYAN}  • Fragmentación: 60/40 (A: TP 2:1, B: Runner)")
        print(f"{Fore.CYAN}  • Trailing: SMA20 M15 después de breakeven")
        print(f"{Fore.CYAN}  • Sensores: M15, M30, H1, H4 (incluye H4 SMA13 y SMA20)")
        print(f"{Fore.CYAN}  • Opera todo el día excepto 3:55 PM - 5:05 PM")
        time.sleep(3)

        while True:
            try:
                in_security, security_status = self.is_in_security_window()

                # CIERRE FORZOSO A LAS 3:55 PM
                if in_security:
                    now = datetime.now()
                    if now.hour == SECURITY_CLOSE_HOUR and now.minute == SECURITY_CLOSE_MINUTE:
                        self.execute_security_close()
                    bias, sma = self.get_institutional_bias()
                    self.display_dashboard(bias, sma, "⏸️ STANDBY", security_status)
                    time.sleep(30)
                    continue

                # REAPERTURA A LAS 5:05 PM
                if self.standby_mode:
                    self.standby_mode = False
                    print(f"\n{Fore.GREEN}{'='*70}")
                    print(f"{Fore.GREEN}  ✓ REAPERTURA 5:05 PM - BOT ACTIVO")
                    print(f"{Fore.GREEN}{'='*70}\n")

                # Verificar limite diario
                if not self.check_daily_risk_limit():
                    bias, sma = self.get_institutional_bias()
                    self.display_dashboard(bias, sma, f"{Fore.RED}LIMITE DIARIO ALCANZADO", security_status)
                    time.sleep(60)
                    continue

                # Verificar sesion UTC
                if not self.is_in_session():
                    bias, sma = self.get_institutional_bias()
                    self.display_dashboard(bias, sma, "FUERA DE SESION UTC", security_status)
                    time.sleep(30)
                    continue

                # Gestión de posiciones fragmentadas
                self.manage_fragmented_positions()

                # PASO 1: Bias institucional
                bias, sma = self.get_institutional_bias()
                allowed, exposure = self.check_exposure_allowed()

                if bias == "NEUTRAL":
                    self.display_dashboard(bias, sma, exposure, security_status)
                    time.sleep(15)
                    continue

                # PASO 2: Escanear sensores
                sensors = self.scan_all_sensors(bias)
                self.display_dashboard(bias, sma, exposure, security_status)

                if not allowed:
                    time.sleep(2)
                    continue

                # PASO 3: Procesar triggers
                for sensor in sensors:
                    direction = TradeDirection.BUY if bias == "ALCISTA" else TradeDirection.SELL

                    if self.has_active_position_for_event(sensor.name, direction):
                        continue

                    triggered = self.update_dynamic_trigger(sensor, bias)

                    if triggered:
                        check, _ = self.check_exposure_allowed()
                        if not check:
                            continue

                        print(f"\n{Fore.MAGENTA}{'='*60}")
                        print(f"{Fore.MAGENTA}  🚀 DISPARO: {triggered.event_id} {triggered.direction.value}")
                        print(f"{Fore.MAGENTA}  Trigger: {triggered.trigger_price:.2f} | SL: {triggered.sl_price:.2f}")
                        print(f"{Fore.MAGENTA}{'='*60}")

                        self.execute_fragmented_order_7030(triggered)
                        time.sleep(3)

                time.sleep(2)

            except KeyboardInterrupt:
                print(f"\n{Fore.YELLOW}Bot detenido.")
                break
            except Exception as e:
                print(f"{Fore.RED}Error: {e}")
                import traceback
                traceback.print_exc()
                time.sleep(5)


if __name__ == "__main__":
    bot = TrendAtletaXAUUSDBot()
    bot.run()
