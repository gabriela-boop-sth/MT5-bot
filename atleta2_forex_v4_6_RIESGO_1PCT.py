import MetaTrader5 as mt5
import pandas as pd
import time
import os
from datetime import datetime
from colorama import Fore, init
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Tuple
from enum import Enum

init(autoreset=True)

LOGIN = 101582197
PASSWORD = "-jFs0kOs"
SERVER = "MetaQuotes-Demo"

SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "USDCAD"]

MAGIC_NUMBERS = {
    "EURUSD": 3000,
    "GBPUSD": 3100,
    "USDJPY": 3200,
    "USDCAD": 3300,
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
    symbol: str = ""


@dataclass
class FragmentedPosition:
    ticket_a: int = 0
    ticket_b: int = 0
    ticket_c: int = 0
    origin_timeframe: str = ""
    origin_tf_value: int = 0
    entry_price: float = 0.0
    original_sl: float = 0.0
    direction: Optional[TradeDirection] = None
    breakeven_activated: bool = False
    mission_a_closed: bool = False
    is_active: bool = False
    event_id: str = ""
    sma_period: int = 20
    symbol: str = ""
    last_h1_candle_time: int = 0
    volume_b: float = 0.0
    volume_c: float = 0.0
    comment_a: str = ""
    comment_b: str = ""
    comment_c: str = ""
    breakeven_sl: float = 0.0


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
    symbol: str = ""


@dataclass
class SymbolState:
    symbol: str
    magic_base: int
    point: float = 0.0
    digits: int = 0
    institutional_bias: str = "NEUTRAL"
    sma200_h4: Optional[float] = None
    sensors: Dict[str, TimeframeSensor] = field(default_factory=dict)
    active_triggers: Dict[str, DynamicTrigger] = field(default_factory=dict)
    fragmented_positions: List[FragmentedPosition] = field(default_factory=list)


class TrendAtletaForexBot:
    
    def _get_filling_mode(self, symbol: str) -> int:
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            return mt5.ORDER_FILLING_IOC
        filling_mode = symbol_info.filling_mode
        if filling_mode & 1:
            return mt5.ORDER_FILLING_FOK
        elif filling_mode & 2:
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN
    
    def __init__(self):
        self.symbols = SYMBOLS
        self.magic_numbers = MAGIC_NUMBERS
        self.risk_percent = 0.01  # RIESGO MÁXIMO: 1% del balance por trade
        self.symbol_states: Dict[str, SymbolState] = {}
        self.commission_per_lot = 7.0
        
        self.event_configs = [
            {"tf_name": "M15", "tf_value": mt5.TIMEFRAME_M15, "sma_period": 20},
            {"tf_name": "M30", "tf_value": mt5.TIMEFRAME_M30, "sma_period": 13},
            {"tf_name": "M30", "tf_value": mt5.TIMEFRAME_M30, "sma_period": 20},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 8},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 13},
            {"tf_name": "H1", "tf_value": mt5.TIMEFRAME_H1, "sma_period": 20},
        ]
        
        self.trigger_timeframe = mt5.TIMEFRAME_M5
        self.value_zone_points = 200
        self.slope_threshold_points = 30
        self.sl_buffer_pips = 2
        self.trailing_buffer_pips = 0.5
        self.pivot_lookback_candles = 3
        
        self.fragment_ratios = {"A": 0.70, "B": 0.20, "C": 0.10}
        self.tp_ratio_a = 1.0
        self.tp_ratio_b = 2.0
        self.breakeven_buffer_pips = 2
        
        self.MAX_TOTAL_LOTS = 5.0
        self.close_all_hour = 15
        self.close_all_minute = 55
        self.resume_hour = 17
        self.resume_minute = 5

    def _generate_event_id(self, symbol: str, tf_name: str, sma_period: int) -> str:
        return f"{symbol}_{tf_name}_SMA{sma_period}"

    def _generate_event_magic(self, symbol: str, event_id: str) -> int:
        base_magic = self.magic_numbers.get(symbol, 3000)
        event_offsets = {
            "M15_SMA20": 0, "M30_SMA13": 2, "M30_SMA20": 3,
            "H1_SMA8": 4, "H1_SMA13": 5, "H1_SMA20": 6,
        }
        event_key = "_".join(event_id.split("_")[1:])
        return base_magic + event_offsets.get(event_key, 0)

    def connect(self):
        if not mt5.initialize(login=LOGIN, password=PASSWORD, server=SERVER):
            print(f"{Fore.RED}Error al conectar: {mt5.last_error()}")
            quit()
        
        for symbol in self.symbols:
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is None:
                continue
            if not symbol_info.visible:
                mt5.symbol_select(symbol, True)
            
            state = SymbolState(
                symbol=symbol,
                magic_base=self.magic_numbers.get(symbol, 3000),
                point=symbol_info.point,
                digits=symbol_info.digits
            )
            
            for config in self.event_configs:
                event_id = self._generate_event_id(symbol, config["tf_name"], config["sma_period"])
                state.sensors[event_id] = TimeframeSensor(
                    name=event_id, tf_name=config["tf_name"],
                    tf_value=config["tf_value"], sma_period=config["sma_period"], symbol=symbol
                )
            
            self.symbol_states[symbol] = state
            print(f"{Fore.GREEN}✓ {symbol} | Magic: {state.magic_base}")

    def is_in_safety_window(self) -> Tuple[bool, str]:
        now = datetime.now()
        current_mins = now.hour * 60 + now.minute
        close_mins = self.close_all_hour * 60 + self.close_all_minute
        resume_mins = self.resume_hour * 60 + self.resume_minute
        
        if close_mins <= current_mins < resume_mins or (resume_mins < close_mins and (current_mins >= close_mins or current_mins < resume_mins)):
            return True, f"{Fore.RED}🔴 VENTANA DE SEGURIDAD (CIERRE {self.close_all_hour}:{self.close_all_minute:02d} - RESUME {self.resume_hour}:{self.resume_minute:02d})"
        return False, f"{Fore.GREEN}🟢 OPERANDO"

    def get_institutional_bias(self, symbol: str) -> Tuple[str, Optional[float]]:
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H4, 0, 201)
        if rates is None or len(rates) < 201:
            return "NEUTRAL", None
        
        df = pd.DataFrame(rates)
        sma200 = df['close'].iloc[-201:].mean()
        current = df['close'].iloc[-1]
        
        if current > sma200:
            return "ALCISTA", sma200
        elif current < sma200:
            return "BAJISTA", sma200
        return "NEUTRAL", sma200

    def calculate_sma_slope(self, symbol: str, timeframe: int, period: int, lookback: int = 3) -> Tuple[float, str]:
        rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, period + lookback)
        if rates is None or len(rates) < period + lookback:
            return 0.0, "N/A"
        
        df = pd.DataFrame(rates)
        sma = df['close'].rolling(window=period).mean()
        
        if len(sma) < lookback + 1:
            return 0.0, "N/A"
        
        current_sma = sma.iloc[-1]
        previous_sma = sma.iloc[-lookback - 1]
        
        state = self.symbol_states.get(symbol)
        if state is None:
            return 0.0, "N/A"
        
        slope_pips = (current_sma - previous_sma) / state.point
        
        if slope_pips > self.slope_threshold_points:
            return slope_pips, "⬆️ ALCISTA"
        elif slope_pips < -self.slope_threshold_points:
            return slope_pips, "⬇️ BAJISTA"
        return slope_pips, "➡️ LATERAL"

    def is_price_in_value_zone(self, symbol: str, timeframe: int, period: int) -> Tuple[bool, float, float]:
        rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, period + 1)
        if rates is None or len(rates) < period + 1:
            return False, 0.0, 0.0
        
        df = pd.DataFrame(rates)
        sma = df['close'].rolling(window=period).mean().iloc[-1]
        current = df['close'].iloc[-1]
        
        state = self.symbol_states.get(symbol)
        if state is None:
            return False, 0.0, 0.0
        
        distance_points = abs(current - sma) / state.point
        in_zone = distance_points <= self.value_zone_points
        
        return in_zone, distance_points, sma

    def scan_all_sensors(self, symbol: str, bias: str) -> List[TimeframeSensor]:
        state = self.symbol_states.get(symbol)
        if state is None:
            return []
        
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return []
        current_price = tick.bid
        
        valid_sensors = []
        
        for event_id, sensor in state.sensors.items():
            in_zone, distance, sma_value = self.is_price_in_value_zone(symbol, sensor.tf_value, sensor.sma_period)
            slope_value, slope_status = self.calculate_sma_slope(symbol, sensor.tf_value, sensor.sma_period, self.pivot_lookback_candles)
            
            sensor.in_zone = in_zone
            sensor.distance = distance
            sensor.sma_value = sma_value
            sensor.slope_value = slope_value
            sensor.slope_status = slope_status
            sensor.current_price = current_price
            
            slope_valid = (bias == "ALCISTA" and "ALCISTA" in slope_status) or (bias == "BAJISTA" and "BAJISTA" in slope_status)
            sensor.slope_valid = slope_valid
            sensor.zone_valid = in_zone and slope_valid
            
            if sensor.zone_valid:
                valid_sensors.append(sensor)
        
        return valid_sensors

    def update_dynamic_trigger(self, symbol: str, sensor: TimeframeSensor, bias: str) -> Optional[DynamicTrigger]:
        state = self.symbol_states.get(symbol)
        if state is None:
            return None
        
        event_id = sensor.name
        
        if event_id not in state.active_triggers:
            state.active_triggers[event_id] = DynamicTrigger(symbol=symbol, event_id=event_id)
        
        trigger = state.active_triggers[event_id]
        
        rates_m5 = mt5.copy_rates_from_pos(symbol, self.trigger_timeframe, 0, 2)
        if rates_m5 is None or len(rates_m5) < 2:
            return None
        
        current_candle = rates_m5[-1]
        previous_candle = rates_m5[-2]
        current_candle_time = int(current_candle['time'])
        
        if trigger.last_candle_time == current_candle_time:
            return None
        
        direction = TradeDirection.BUY if bias == "ALCISTA" else TradeDirection.SELL
        
        if not sensor.zone_valid:
            if trigger.active:
                trigger.active = False
                trigger.trigger_price = 0.0
                trigger.sl_price = 0.0
            return None
        
        if not trigger.active:
            trigger.active = True
            trigger.direction = direction
            trigger.origin_timeframe = sensor.tf_name
            trigger.origin_tf_value = sensor.tf_value
            trigger.sma_origin = sensor.sma_value
            trigger.sma_period = sensor.sma_period
            trigger.last_candle_time = current_candle_time
            
            if direction == TradeDirection.BUY:
                trigger.trigger_price = previous_candle['high']
                local_low = min(previous_candle['low'], current_candle['low'])
                trigger.sl_price = local_low - (self.sl_buffer_pips * 10 * state.point)
            else:
                trigger.trigger_price = previous_candle['low']
                local_high = max(previous_candle['high'], current_candle['high'])
                trigger.sl_price = local_high + (self.sl_buffer_pips * 10 * state.point)
            
            return None
        
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return None
        
        current_price = tick.ask if direction == TradeDirection.BUY else tick.bid
        
        if direction == TradeDirection.BUY:
            if current_price >= trigger.trigger_price:
                triggered_obj = DynamicTrigger(
                    active=True, direction=direction, origin_timeframe=trigger.origin_timeframe,
                    origin_tf_value=trigger.origin_tf_value, trigger_price=trigger.trigger_price,
                    sl_price=trigger.sl_price, sma_origin=trigger.sma_origin,
                    sma_period=trigger.sma_period, event_id=event_id, symbol=symbol
                )
                del state.active_triggers[event_id]
                return triggered_obj
        else:
            if current_price <= trigger.trigger_price:
                triggered_obj = DynamicTrigger(
                    active=True, direction=direction, origin_timeframe=trigger.origin_timeframe,
                    origin_tf_value=trigger.origin_tf_value, trigger_price=trigger.trigger_price,
                    sl_price=trigger.sl_price, sma_origin=trigger.sma_origin,
                    sma_period=trigger.sma_period, event_id=event_id, symbol=symbol
                )
                del state.active_triggers[event_id]
                return triggered_obj
        
        return None

    def calculate_lot_size(self, symbol: str, sl_distance_pips: float) -> float:
        """
        CÁLCULO DINÁMICO DE RIESGO: MÁXIMO 1% DEL BALANCE
        Ajusta el tamaño del lote según la distancia del SL para garantizar
        que el riesgo total nunca exceda el 1% del balance de la cuenta.
        """
        account_info = mt5.account_info()
        if account_info is None:
            return 0.01
        
        balance = account_info.balance
        # RIESGO MÁXIMO: 1% del balance
        risk_amount = balance * self.risk_percent
        
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            return 0.01
        
        tick_value = symbol_info.trade_tick_value
        tick_size = symbol_info.trade_tick_size
        point = symbol_info.point
        
        if tick_size == 0 or point == 0:
            return 0.01
        
        # Convertir distancia de pips a precio
        sl_distance_price = sl_distance_pips * 10 * point
        
        # Calcular valor por lote por punto
        value_per_lot_per_point = (tick_value / tick_size) * point
        
        if value_per_lot_per_point == 0:
            return 0.01
        
        # FÓRMULA DE RIESGO DINÁMICO:
        # Lote = Monto en Riesgo / (Distancia SL en precio × Valor por punto)
        lot_size = risk_amount / (sl_distance_price * (value_per_lot_per_point / point))
        
        # Ajustar al step del broker
        lot_step = symbol_info.volume_step
        lot_min = symbol_info.volume_min
        lot_max = symbol_info.volume_max
        
        lot_size = max(lot_min, min(lot_max, round(lot_size / lot_step) * lot_step))
        
        return lot_size

    def execute_fragmented_order(self, symbol: str, trigger: DynamicTrigger):
        """
        FRAGMENTACIÓN 70/20/10:
        - Posición A (70%): TP fijo en 1:1
        - Posición B (20%): TP fijo en 2:1
        - Posición C (10%): Runner con trailing SMA20 M30
        
        GARANTÍA DE RIESGO: El lote total se calcula para que el riesgo
        total sea exactamente 1% del balance, ajustado según el SL.
        """
        state = self.symbol_states.get(symbol)
        if state is None:
            return
        
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return
        
        entry_price = tick.ask if trigger.direction == TradeDirection.BUY else tick.bid
        sl_distance_pips = abs(entry_price - trigger.sl_price) / (state.point * 10)
        
        if sl_distance_pips < 5:
            print(f"{Fore.RED}  ⚠️ SL muy ajustado ({sl_distance_pips:.1f} pips), operación cancelada.")
            return
        
        # CÁLCULO DINÁMICO: Lote total para riesgo de 1%
        total_lot = self.calculate_lot_size(symbol, sl_distance_pips)
        
        if total_lot < 0.01:
            print(f"{Fore.RED}  ⚠️ Lote calculado muy pequeño, operación cancelada.")
            return
        
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            return
        
        lot_step = symbol_info.volume_step
        lot_min = symbol_info.volume_min
        
        # Fragmentación 70/20/10 manteniendo el riesgo total en 1%
        lot_a = total_lot * self.fragment_ratios["A"]  # 70%
        lot_b = total_lot * self.fragment_ratios["B"]  # 20%
        lot_c = total_lot * self.fragment_ratios["C"]  # 10%
        
        # Redondear según step del broker
        lot_a = max(lot_min, round(lot_a / lot_step) * lot_step)
        lot_b = max(lot_min, round(lot_b / lot_step) * lot_step)
        lot_c = max(lot_min, round(lot_c / lot_step) * lot_step)
        
        # Verificar que la suma no exceda el total calculado
        total_rounded = lot_a + lot_b + lot_c
        if total_rounded > total_lot:
            # Ajustar la posición C (la más pequeña) para no exceder
            lot_c = max(lot_min, total_lot - lot_a - lot_b)
        
        # Calcular y mostrar el riesgo real
        account_info = mt5.account_info()
        if account_info:
            tick_value = symbol_info.trade_tick_value
            tick_size = symbol_info.trade_tick_size
            point = symbol_info.point
            value_per_lot_per_point = (tick_value / tick_size) * point if tick_size > 0 else 0
            
            if value_per_lot_per_point > 0:
                actual_risk = (lot_a + lot_b + lot_c) * sl_distance_pips * 10 * point * (value_per_lot_per_point / point)
                risk_percent_actual = (actual_risk / account_info.balance) * 100
                print(f"{Fore.CYAN}  💰 Riesgo: ${actual_risk:.2f} ({risk_percent_actual:.2f}% del balance | Máx: 1.00%)")
        
        tp_distance_a = sl_distance_pips * self.tp_ratio_a
        tp_price_a = entry_price + (tp_distance_a * 10 * state.point) if trigger.direction == TradeDirection.BUY else entry_price - (tp_distance_a * 10 * state.point)
        
        tp_distance_b = sl_distance_pips * self.tp_ratio_b
        tp_price_b = entry_price + (tp_distance_b * 10 * state.point) if trigger.direction == TradeDirection.BUY else entry_price - (tp_distance_b * 10 * state.point)
        
        event_magic = self._generate_event_magic(symbol, trigger.event_id)
        order_type = mt5.ORDER_TYPE_BUY if trigger.direction == TradeDirection.BUY else mt5.ORDER_TYPE_SELL
        
        comment_base = f"{trigger.event_id}"
        comment_a = f"{comment_base}_A_{event_magic}"
        comment_b = f"{comment_base}_B_{event_magic}"
        comment_c = f"{comment_base}_C_{event_magic}"
        
        filling_mode = self._get_filling_mode(symbol)
        
        request_a = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": lot_a,
            "type": order_type, "price": entry_price, "sl": trigger.sl_price,
            "tp": tp_price_a, "deviation": 10, "magic": event_magic,
            "comment": comment_a, "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_mode
        }
        
        result_a = mt5.order_send(request_a)
        if result_a is None or result_a.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"{Fore.RED}  ❌ Fallo Misión A: {result_a.comment if result_a else 'Sin respuesta'}")
            return
        
        ticket_a = result_a.order
        print(f"{Fore.GREEN}  ✅ Misión A ejecutada: #{ticket_a} | {lot_a:.2f} lots | TP: {tp_price_a:.5f}")
        
        time.sleep(0.2)
        
        request_b = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": lot_b,
            "type": order_type, "price": entry_price, "sl": trigger.sl_price,
            "tp": tp_price_b, "deviation": 10, "magic": event_magic,
            "comment": comment_b, "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_mode
        }
        
        result_b = mt5.order_send(request_b)
        if result_b is None or result_b.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"{Fore.RED}  ❌ Fallo Misión B: {result_b.comment if result_b else 'Sin respuesta'}")
        else:
            ticket_b = result_b.order
            print(f"{Fore.GREEN}  ✅ Misión B ejecutada: #{ticket_b} | {lot_b:.2f} lots | TP: {tp_price_b:.5f}")
        
        time.sleep(0.2)
        
        request_c = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": lot_c,
            "type": order_type, "price": entry_price, "sl": trigger.sl_price,
            "deviation": 10, "magic": event_magic, "comment": comment_c,
            "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling_mode
        }
        
        result_c = mt5.order_send(request_c)
        if result_c is None or result_c.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"{Fore.RED}  ❌ Fallo Misión C: {result_c.comment if result_c else 'Sin respuesta'}")
        else:
            ticket_c = result_c.order
            print(f"{Fore.GREEN}  ✅ Misión C ejecutada: #{ticket_c} | {lot_c:.2f} lots | Runner (sin TP)")
        
        if result_b and result_b.retcode == mt5.TRADE_RETCODE_DONE and result_c and result_c.retcode == mt5.TRADE_RETCODE_DONE:
            frag_pos = FragmentedPosition(
                ticket_a=ticket_a, ticket_b=result_b.order, ticket_c=result_c.order,
                origin_timeframe=trigger.origin_timeframe, origin_tf_value=trigger.origin_tf_value,
                entry_price=entry_price, original_sl=trigger.sl_price,
                direction=trigger.direction, is_active=True, event_id=trigger.event_id,
                sma_period=trigger.sma_period, symbol=symbol, volume_b=lot_b, volume_c=lot_c,
                comment_a=comment_a, comment_b=comment_b, comment_c=comment_c
            )
            state.fragmented_positions.append(frag_pos)
            
            print(f"{Fore.MAGENTA}  🎯 Posición fragmentada registrada: {trigger.event_id}")

    def find_position_by_comment(self, symbol: str, comment: str) -> Optional[object]:
        positions = mt5.positions_get(symbol=symbol)
        if positions is None or len(positions) == 0:
            return None
        for pos in positions:
            if pos.comment == comment:
                return pos
        return None

    def has_active_position_for_event(self, symbol: str, event_id: str, direction: TradeDirection) -> bool:
        state = self.symbol_states.get(symbol)
        if state is None:
            return False
        
        for frag_pos in state.fragmented_positions:
            if not frag_pos.is_active:
                continue
            if frag_pos.event_id != event_id:
                continue
            if frag_pos.direction != direction:
                continue
            
            pos_a = self.find_position_by_comment(symbol, frag_pos.comment_a)
            pos_b = self.find_position_by_comment(symbol, frag_pos.comment_b)
            pos_c = self.find_position_by_comment(symbol, frag_pos.comment_c)
            
            if pos_a or pos_b or pos_c:
                return True
        
        return False

    def manage_positions_mt5(self):
        for symbol, state in self.symbol_states.items():
            positions_to_remove = []
            
            for frag_pos in state.fragmented_positions:
                if not frag_pos.is_active:
                    continue
                
                pos_a = self.find_position_by_comment(symbol, frag_pos.comment_a)
                pos_b = self.find_position_by_comment(symbol, frag_pos.comment_b)
                pos_c = self.find_position_by_comment(symbol, frag_pos.comment_c)
                
                if pos_a is None and pos_b is None and pos_c is None:
                    frag_pos.is_active = False
                    positions_to_remove.append(frag_pos)
                    continue
                
                if pos_a is None and not frag_pos.mission_a_closed:
                    frag_pos.mission_a_closed = True
                
                if pos_a is None and not frag_pos.breakeven_activated:
                    account_info = mt5.account_info()
                    if account_info:
                        balance = account_info.balance
                        commission_usd_b = (frag_pos.volume_b / 0.01) * self.commission_per_lot
                        commission_usd_c = (frag_pos.volume_c / 0.01) * self.commission_per_lot
                        total_commission = commission_usd_b + commission_usd_c
                        
                        commission_pips = total_commission / (balance * self.risk_percent) * abs(frag_pos.entry_price - frag_pos.original_sl) / (state.point * 10)
                        
                        breakeven_distance_pips = commission_pips + self.breakeven_buffer_pips
                        
                        if frag_pos.direction == TradeDirection.BUY:
                            new_sl = frag_pos.entry_price + (breakeven_distance_pips * 10 * state.point)
                        else:
                            new_sl = frag_pos.entry_price - (breakeven_distance_pips * 10 * state.point)
                        
                        frag_pos.breakeven_sl = new_sl
                        
                        if pos_b:
                            self.modify_position_sl(symbol, pos_b.ticket, new_sl)
                        if pos_c:
                            self.modify_position_sl(symbol, pos_c.ticket, new_sl)
                        
                        frag_pos.breakeven_activated = True
                        print(f"{Fore.CYAN}  🛡️ Breakeven activado: {symbol} {frag_pos.event_id} | Nuevo SL: {new_sl:.5f}")
                
                if frag_pos.breakeven_activated and pos_c:
                    rates_m30 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M30, 0, 21)
                    if rates_m30 is not None and len(rates_m30) >= 21:
                        df_m30 = pd.DataFrame(rates_m30)
                        sma20_m30 = df_m30['close'].rolling(window=20).mean().iloc[-1]
                        
                        current_sl = pos_c.sl
                        
                        if frag_pos.direction == TradeDirection.BUY:
                            trailing_sl = sma20_m30 - (self.trailing_buffer_pips * 10 * state.point)
                            trailing_sl = max(trailing_sl, frag_pos.breakeven_sl)
                            
                            if trailing_sl > current_sl:
                                self.modify_position_sl(symbol, pos_c.ticket, trailing_sl)
                        else:
                            trailing_sl = sma20_m30 + (self.trailing_buffer_pips * 10 * state.point)
                            trailing_sl = min(trailing_sl, frag_pos.breakeven_sl)
                            
                            if trailing_sl < current_sl:
                                self.modify_position_sl(symbol, pos_c.ticket, trailing_sl)
            
            for pos in positions_to_remove:
                state.fragmented_positions.remove(pos)

    def modify_position_sl(self, symbol: str, ticket: int, new_sl: float) -> bool:
        position = mt5.positions_get(ticket=ticket)
        if position is None or len(position) == 0:
            return False
        
        pos = position[0]
        
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": symbol,
            "position": ticket,
            "sl": new_sl,
            "tp": pos.tp
        }
        
        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            return False
        
        return True

    def get_all_bot_positions(self, symbol: str) -> List:
        positions = mt5.positions_get(symbol=symbol)
        if positions is None:
            return []
        
        magic_base = self.magic_numbers.get(symbol, 3000)
        bot_positions = [pos for pos in positions if magic_base <= pos.magic < magic_base + 100]
        
        return bot_positions

    def verificar_exposicion_mt5(self, symbol: str) -> bool:
        """
        Verifica si hay riesgo activo en el símbolo.
        Retorna True si hay posiciones con SL por debajo del breakeven (precio de entrada).
        Retorna False si no hay posiciones O si todas están en breakeven o superior.
        """
        positions = self.get_all_bot_positions(symbol)
        
        # Si no hay posiciones, puede operar
        if len(positions) == 0:
            return False
        
        # Verificar cada posición
        for pos in positions:
            # Si no tiene SL, hay riesgo
            if pos.sl == 0:
                return True
            
            # Para BUY: si el SL está por debajo o igual al precio de entrada, hay riesgo
            if pos.type == mt5.ORDER_TYPE_BUY:
                if pos.sl <= pos.price_open:
                    return True
            
            # Para SELL: si el SL está por encima o igual al precio de entrada, hay riesgo
            if pos.type == mt5.ORDER_TYPE_SELL:
                if pos.sl >= pos.price_open:
                    return True
        
        # Si llegamos aquí, todas las posiciones están en breakeven o superior
        return False

    def get_total_bot_positions(self) -> Tuple[int, float]:
        all_positions = mt5.positions_get()
        if all_positions is None:
            return 0, 0.0
        
        count = 0
        total_profit = 0.0
        
        for pos in all_positions:
            for symbol, magic_base in self.magic_numbers.items():
                if magic_base <= pos.magic < magic_base + 100:
                    count += 1
                    total_profit += pos.profit
                    break
        
        return count, total_profit

    def count_positions_by_status(self, symbol: str) -> Tuple[int, int]:
        positions = self.get_all_bot_positions(symbol)
        
        en_riesgo = 0
        protegidas = 0
        
        for pos in positions:
            if pos.sl == 0:
                en_riesgo += 1
            elif pos.type == mt5.ORDER_TYPE_BUY:
                if pos.sl <= pos.price_open:
                    en_riesgo += 1
                else:
                    protegidas += 1
            else:
                if pos.sl >= pos.price_open:
                    en_riesgo += 1
                else:
                    protegidas += 1
        
        return en_riesgo, protegidas

    def close_all_positions_and_orders(self):
        print(f"\n{Fore.YELLOW}{'═' * 60}")
        print(f"{Fore.YELLOW}  ⏰ CIERRE DE EMERGENCIA - {datetime.now().strftime('%H:%M:%S')}")
        print(f"{Fore.YELLOW}{'═' * 60}")
        
        for symbol in self.symbols:
            positions = self.get_all_bot_positions(symbol)
            
            for pos in positions:
                tick = mt5.symbol_info_tick(symbol)
                if tick is None:
                    continue
                
                close_price = tick.bid if pos.type == mt5.ORDER_TYPE_BUY else tick.ask
                filling_mode = self._get_filling_mode(symbol)
                
                request = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": symbol,
                    "volume": pos.volume,
                    "type": mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY,
                    "position": pos.ticket,
                    "price": close_price,
                    "deviation": 10,
                    "magic": pos.magic,
                    "comment": f"EMERGENCY_CLOSE_{pos.comment}",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": filling_mode
                }
                
                result = mt5.order_send(request)
                if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                    print(f"{Fore.GREEN}  ✅ Cerrada posición #{pos.ticket} ({symbol})")
                else:
                    print(f"{Fore.RED}  ❌ Error al cerrar #{pos.ticket}: {result.comment if result else 'Sin respuesta'}")
                
                time.sleep(0.1)
        
        for symbol, state in self.symbol_states.items():
            state.fragmented_positions.clear()
            state.active_triggers.clear()
        
        print(f"{Fore.YELLOW}{'═' * 60}")
        print(f"{Fore.GREEN}  ✓ Cierre de emergencia completado")

    def get_mission_status(self, symbol: str) -> Dict[str, str]:
        status = {"A": "⚪", "B": "⚪", "C": "⚪"}
        
        state = self.symbol_states.get(symbol)
        if state is None:
            return status
        
        for frag_pos in state.fragmented_positions:
            if not frag_pos.is_active:
                continue
            pos_a = self.find_position_by_comment(symbol, frag_pos.comment_a)
            pos_b = self.find_position_by_comment(symbol, frag_pos.comment_b)
            pos_c = self.find_position_by_comment(symbol, frag_pos.comment_c)
            
            status["A"] = "🟢" if pos_a else "✅"
            status["B"] = "🛡️" if pos_b and frag_pos.breakeven_activated else "🟡" if pos_b else "✅"
            status["C"] = "🏃" if pos_c and frag_pos.breakeven_activated else "🟡" if pos_c else "✅"
        return status

    def display_dashboard(self, safety_status: str = ""):
        clear_screen()
        acc = mt5.account_info()
        if acc is None:
            print(f"{Fore.RED}Esperando conexión...")
            return
        
        now = datetime.now()
        total_pos, total_profit = self.get_total_bot_positions()
        
        print(f"{Fore.YELLOW}{'═' * 100}")
        print(f"{Fore.YELLOW}  🏃 BOT ATLETA FOREX v4.6 - MODELO 70/20/10 - TRAILING SMA20 M30")
        print(f"{Fore.YELLOW}{'═' * 100}")
        print(f"  {Fore.WHITE}📅 {now.strftime('%Y-%m-%d %H:%M:%S')} | {safety_status}")
        print()
        
        print(f"{Fore.YELLOW}{'─' * 100}")
        print(f"  {Fore.WHITE}💰 Balance: ${acc.balance:,.2f} | Equity: ${acc.equity:,.2f}")
        profit_color = Fore.GREEN if total_profit >= 0 else Fore.RED
        print(f"  {Fore.WHITE}📊 Posiciones: {total_pos} | Profit: {profit_color}${total_profit:,.2f}")
        print(f"  {Fore.WHITE}⚠️ Riesgo MÁXIMO por trade: {Fore.CYAN}1% = ${acc.balance * 0.01:,.2f}")
        print()
        
        print(f"{Fore.YELLOW}{'─' * 100}")
        print(f"  {Fore.WHITE}📋 CONFIGURACIÓN:")
        print(f"      Zona: {Fore.CYAN}±{self.value_zone_points} pts{Fore.WHITE} | Slope: {Fore.CYAN}±{self.slope_threshold_points} pts")
        print(f"      Modelo: {Fore.CYAN}70% (TP 1:1) + 20% (TP 2:1) + 10% (Runner SMA20 M30)")
        print(f"      BE: {Fore.CYAN}Entry + Comisión + {self.breakeven_buffer_pips} pips")
        print(f"      Trailing: {Fore.MAGENTA}SMA20 M30 (nunca por debajo de BE)")
        print()
        
        print(f"{Fore.YELLOW}{'─' * 100}")
        print(f"  {Fore.WHITE}📡 ESTADO POR PAR:")
        print()
        
        for symbol, state in self.symbol_states.items():
            tick = mt5.symbol_info_tick(symbol)
            current_price = tick.bid if tick else 0
            
            positions = self.get_all_bot_positions(symbol)
            en_riesgo, protegidas = self.count_positions_by_status(symbol)
            
            if state.institutional_bias == "ALCISTA":
                bias_color, bias_icon = Fore.GREEN, "🟢 ALCISTA"
            elif state.institutional_bias == "BAJISTA":
                bias_color, bias_icon = Fore.RED, "🔴 BAJISTA"
            else:
                bias_color, bias_icon = Fore.YELLOW, "⚪ NEUTRAL"
            
            if len(positions) == 0:
                exposure_str = f"{Fore.WHITE}LIBRE"
                can_trade = True
            elif en_riesgo > 0:
                exposure_str = f"{Fore.RED}🔒 BLOQUEADO ({en_riesgo} en riesgo)"
                can_trade = False
            else:
                exposure_str = f"{Fore.GREEN}✓ PROTEGIDO ({protegidas} en BE)"
                can_trade = True
            
            missions = self.get_mission_status(symbol)
            missions_str = f"A{missions['A']} B{missions['B']} C{missions['C']}"
            
            if can_trade and state.institutional_bias != "NEUTRAL":
                trade_light = f"{Fore.GREEN}🟢 PUEDE OPERAR"
            elif state.institutional_bias == "NEUTRAL":
                trade_light = f"{Fore.YELLOW}⚪ SIN BIAS"
            else:
                trade_light = f"{Fore.RED}🔴 BLOQUEADO"
            
            print(f"  {Fore.CYAN}┌─ {symbol} ────────────────────────────────────────────────────────────────────────┐")
            print(f"  {Fore.CYAN}│  {Fore.WHITE}Precio: {current_price:.5f} | Marea H4: {bias_color}{bias_icon}")
            print(f"  {Fore.CYAN}│  {Fore.WHITE}Estado: {exposure_str} | {trade_light}")
            
            if any(v != "⚪" for v in missions.values()):
                print(f"  {Fore.CYAN}│  {Fore.MAGENTA}Misiones: {missions_str}")
            
            print(f"  {Fore.CYAN}│")
            print(f"  {Fore.CYAN}│  {Fore.WHITE}📡 SENSORES (Zona ±{self.value_zone_points}pts):")
            
            for event_id, sensor in state.sensors.items():
                event_short = event_id.replace(f"{symbol}_", "")
                
                if sensor.zone_valid:
                    sensor_icon = "🟢"
                    sensor_color = Fore.GREEN
                elif sensor.in_zone:
                    sensor_icon = "🟡"
                    sensor_color = Fore.YELLOW
                else:
                    sensor_icon = "⚪"
                    sensor_color = Fore.WHITE
                
                trigger_info = ""
                if sensor.name in state.active_triggers:
                    trigger = state.active_triggers[sensor.name]
                    if trigger.trigger_price > 0:
                        trigger_info = f" | {Fore.MAGENTA}⚡ Trigger: {trigger.trigger_price:.5f}"
                
                slope_str = sensor.slope_status if sensor.slope_status else "N/A"
                print(f"  {Fore.CYAN}│      {sensor_color}{sensor_icon} {event_short}: {sensor.distance:.0f}pts | {slope_str}{trigger_info}")
            
            if positions:
                print(f"  {Fore.CYAN}│")
                print(f"  {Fore.CYAN}│  {Fore.WHITE}📈 POSICIONES ABIERTAS:")
                for pos in positions:
                    pos_type = "🟢 BUY" if pos.type == mt5.ORDER_TYPE_BUY else "🔴 SELL"
                    mission = "A" if "_A_" in (pos.comment or "") else "B" if "_B_" in (pos.comment or "") else "C" if "_C_" in (pos.comment or "") else "?"
                    profit_color = Fore.GREEN if pos.profit >= 0 else Fore.RED
                    print(f"  {Fore.CYAN}│      {mission} #{pos.ticket} {pos_type} | Vol:{pos.volume:.2f} | SL:{pos.sl:.5f} | {profit_color}${pos.profit:.2f}")
            
            print(f"  {Fore.CYAN}└──────────────────────────────────────────────────────────────────────────────────────┘")
            print()
        
        print(f"{Fore.YELLOW}{'═' * 100}")

    def run(self):
        self.connect()
        print(f"\n{Fore.GREEN}✓ Bot Forex v4.6 iniciado")
        print(f"{Fore.CYAN}  Pares: {', '.join(self.symbols)}")
        print(f"{Fore.YELLOW}  Riesgo MÁXIMO por trade: 1% del balance (dinámico según SL)")
        print(f"{Fore.YELLOW}  Trailing: SMA20 M30 (nunca por debajo de BE)")
        time.sleep(3)
        
        emergency_close_executed = False
        last_day = None
        
        while True:
            try:
                now = datetime.now()
                in_safety, safety_status = self.is_in_safety_window()
                
                if last_day != now.date():
                    emergency_close_executed = False
                    last_day = now.date()
                
                if now.hour == self.close_all_hour and now.minute >= self.close_all_minute and not emergency_close_executed:
                    self.close_all_positions_and_orders()
                    emergency_close_executed = True
                
                if in_safety:
                    self.display_dashboard(safety_status)
                    print(f"\n{Fore.YELLOW}  ⏳ Esperando hasta {self.resume_hour}:{self.resume_minute:02d}")
                    time.sleep(30)
                    continue
                
                self.manage_positions_mt5()
                
                for symbol, state in self.symbol_states.items():
                    bias, sma200 = self.get_institutional_bias(symbol)
                    state.institutional_bias = bias
                    state.sma200_h4 = sma200
                    
                    if bias == "NEUTRAL":
                        continue
                    
                    if self.verificar_exposicion_mt5(symbol):
                        continue
                    
                    sensors = self.scan_all_sensors(symbol, bias)
                    
                    for sensor in sensors:
                        direction = TradeDirection.BUY if bias == "ALCISTA" else TradeDirection.SELL
                        
                        if self.has_active_position_for_event(symbol, sensor.name, direction):
                            continue
                        
                        triggered = self.update_dynamic_trigger(symbol, sensor, bias)
                        
                        if triggered:
                            if self.verificar_exposicion_mt5(symbol):
                                continue
                            
                            print(f"\n{Fore.MAGENTA}{'═' * 60}")
                            print(f"{Fore.MAGENTA}  🚀 ¡SEÑAL! - {symbol} - {triggered.direction.value}")
                            print(f"{Fore.MAGENTA}{'═' * 60}")
                            
                            self.execute_fragmented_order(symbol, triggered)
                            time.sleep(2)
                
                self.display_dashboard(safety_status)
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
    bot = TrendAtletaForexBot()
    bot.run()
