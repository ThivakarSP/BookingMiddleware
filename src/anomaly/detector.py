import asyncio
import math
import yaml
import os
from typing import Dict, List, Any
from datetime import datetime, timezone
from sqlalchemy import select, and_
from sqlalchemy.orm import Session
from src.data.models import Booking, AnomalyAlert
from src.anomaly.feature_extractor import extract_features

config_path = os.path.join(os.path.dirname(__file__), '../../config/anomaly_rules.yaml')
with open(config_path, 'r') as f:
    RULES = yaml.safe_load(f)

INTERVAL = RULES['detector']['bucket_interval_seconds']
WINDOW_SIZE = RULES['detector']['window_size']
WARMUP = RULES['detector']['warmup_buckets']

MIN_THRESHOLDS = {
    "volume": RULES['thresholds']['min_volume'],
    "user_concentration": RULES['thresholds']['min_user_concentration'],
    "resource_concentration": RULES['thresholds']['min_resource_concentration'],
    "max_user_velocity": RULES['thresholds']['min_user_velocity']
}

# In-memory rolling window: domain -> feature_name -> list of values
history_windows: Dict[str, Dict[str, List[float]]] = {}

def update_history(domain: str, features: Dict[str, float]):
    if domain not in history_windows:
        history_windows[domain] = {k: [] for k in features.keys()}
        
    for k, v in features.items():
        hist = history_windows[domain][k]
        hist.append(v)
        if len(hist) > WINDOW_SIZE:
            hist.pop(0)

def detect_anomalies(domain: str, features: Dict[str, float]) -> List[Dict[str, Any]]:
    """
    Checks for upper-bound (mu + 3*sigma) anomalies.
    NOTE: Volume drops are explicitly out of scope for this detector. Drops do not
    represent bot or scalping signatures. Only upper-bound spikes are checked.
    """
    alerts = []
    if domain not in history_windows:
        return alerts
        
    for feature_name, current_val in features.items():
        # Minimum absolute-count floor
        if current_val < MIN_THRESHOLDS.get(feature_name, 0.0):
            continue
            
        hist = history_windows[domain][feature_name]
        
        # Suppress during warmup without fabricating a baseline
        if len(hist) < WARMUP:
            continue
            
        # Compute baseline on historical window BEFORE adding current value
        mean = sum(hist) / len(hist)
        variance = sum((x - mean) ** 2 for x in hist) / len(hist)
        sigma = math.sqrt(variance)
        
        if current_val > mean + (3 * sigma):
            alerts.append({
                "anomaly_type": f"{feature_name}_spike",
                "details": {
                    "current_value": current_val,
                    "mean": mean,
                    "sigma": sigma
                }
            })
            
    return alerts

def _sweep_expired_bookings(db_session_factory):
    """
    Background sweeper: marks all pending bookings whose hold has expired
    as 'expired' in the DB. Uses naive UTC for comparison because SQLite
    stores datetimes as naive strings (no timezone info).
    """
    try:
        db = db_session_factory()
        try:
            # SQLite stores hold_expires_at as naive UTC string — compare naive
            now_naive = datetime.utcnow()
            from sqlalchemy import update as sa_update
            from src.data.models import Booking as BookingModel
            stmt = (
                sa_update(BookingModel)
                .where(
                    and_(
                        BookingModel.status == 'pending',
                        BookingModel.hold_expires_at <= now_naive
                    )
                )
                .values(status='expired')
                .execution_options(synchronize_session='fetch')
            )
            result = db.execute(stmt)
            if result.rowcount:
                db.commit()
                print(f"Expiry sweeper: marked {result.rowcount} booking(s) as expired")
            else:
                db.rollback()
        finally:
            db.close()
    except Exception as e:
        print(f"Expiry sweeper error: {e}")


async def run_anomaly_detector(db_session_factory):
    last_check_time = datetime.now(timezone.utc)

    while True:
        await asyncio.sleep(INTERVAL)
        now = datetime.now(timezone.utc)

        # Sweep expired holds every cycle
        _sweep_expired_bookings(db_session_factory)

        try:
            db = db_session_factory()
            try:
                # Strip tzinfo for SQLite comparison (server_default=func.now() is naive)
                last_naive = last_check_time.replace(tzinfo=None)
                stmt = select(Booking).where(Booking.created_at >= last_naive)
                bookings = db.scalars(stmt).all()
                
                by_domain = {}
                for b in bookings:
                    if b.domain not in by_domain:
                        by_domain[b.domain] = []
                    by_domain[b.domain].append(b)
                    
                all_domains = set(by_domain.keys()) | set(history_windows.keys())
                
                for domain in all_domains:
                    domain_bookings = by_domain.get(domain, [])
                    features = extract_features(domain_bookings)
                    
                    alerts = detect_anomalies(domain, features)
                    
                    for a in alerts:
                        db.add(AnomalyAlert(
                            scope=domain,
                            anomaly_type=a["anomaly_type"],
                            severity="high",
                            details=a["details"]
                        ))
                    
                    update_history(domain, features)
                    
                db.commit()
                last_check_time = now
            finally:
                db.close()
        except Exception as e:
            print(f"Anomaly detector error: {e}")
