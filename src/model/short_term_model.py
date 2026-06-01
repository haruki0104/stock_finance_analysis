import pandas as pd
import numpy as np
from pathlib import Path
import lightgbm as lgb
from loguru import logger

from src.features.short_term import FEATURE_COLUMNS


class ShortTermModel:
    def __init__(self, model_path: str = "models/short_term_model.txt"):
        self.model_path = Path(model_path)
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        self._clf: lgb.Booster | None = None
        self._reg: lgb.Booster | None = None

    def train(
        self,
        feature_df: pd.DataFrame,
        label_df: pd.DataFrame | None = None,
        val_split: float = 0.2,
    ) -> dict:
        if label_df is not None and "forward_ret" not in feature_df.columns:
            merged = feature_df.merge(
                label_df[["date", "forward_ret", "label_cls"]], on="date", how="inner"
            )
        else:
            merged = feature_df.copy()
        if merged.empty or len(merged) < 100:
            logger.error(f"Not enough training data: {len(merged)} rows")
            return {}

        merged = merged.sort_values("date").reset_index(drop=True)
        X = merged[FEATURE_COLUMNS].values
        y_reg = merged["forward_ret"].values
        y_cls = (merged["label_cls"] == 1).astype(int).values

        split_idx = int(len(X) * (1 - val_split))
        X_train, X_val = X[:split_idx], X[split_idx:]
        y_reg_train, y_reg_val = y_reg[:split_idx], y_reg[split_idx:]
        y_cls_train, y_cls_val = y_cls[:split_idx], y_cls[split_idx:]

        if len(np.unique(y_cls_train)) < 2:
            logger.warning("Only one class in training data")
            return {}

        params = {
            "objective": "binary",
            "metric": "auc",
            "boosting_type": "gbdt",
            "num_leaves": 31,
            "learning_rate": 0.05,
            "feature_fraction": 0.8,
            "bagging_fraction": 0.8,
            "bagging_freq": 5,
            "verbose": -1,
            "min_data_in_leaf": 20,
        }
        train_data = lgb.Dataset(X_train, label=y_cls_train)
        val_data = lgb.Dataset(X_val, label=y_cls_val, reference=train_data)
        self._clf = lgb.train(
            params,
            train_data,
            valid_sets=[val_data],
            num_boost_round=500,
            callbacks=[lgb.early_stopping(30), lgb.log_evaluation(0)],
        )

        reg_params = {
            "objective": "regression",
            "metric": "rmse",
            "boosting_type": "gbdt",
            "num_leaves": 31,
            "learning_rate": 0.05,
            "feature_fraction": 0.8,
            "bagging_fraction": 0.8,
            "bagging_freq": 5,
            "verbose": -1,
            "min_data_in_leaf": 20,
        }
        reg_train = lgb.Dataset(X_train, label=y_reg_train)
        reg_val = lgb.Dataset(X_val, label=y_reg_val, reference=reg_train)
        self._reg = lgb.train(
            reg_params,
            reg_train,
            valid_sets=[reg_val],
            num_boost_round=500,
            callbacks=[lgb.early_stopping(30), lgb.log_evaluation(0)],
        )

        self.save()
        logger.info(f"Model trained: {len(X_train)} train, {len(X_val)} val")

        return {
            "train_samples": len(X_train),
            "val_samples": len(X_val),
            "auc": float(self._clf.best_score["valid_0"]["auc"]),
            "rmse": float(self._reg.best_score["valid_0"]["rmse"]),
        }

    def predict(self, features: pd.DataFrame) -> pd.DataFrame:
        if self._clf is None or self._reg is None:
            logger.error("Model not loaded")
            return pd.DataFrame()

        X = features[FEATURE_COLUMNS].values
        p_up = self._clf.predict(X)
        exp_return = self._reg.predict(X)
        result = features[["date"]].copy()
        if "stock_id" in features.columns:
            result["stock_id"] = features["stock_id"]
        result["p_up"] = p_up
        result["expected_return"] = exp_return
        return result

    def predict_single(self, feature_row: pd.Series) -> tuple[float, float]:
        if self._clf is None or self._reg is None:
            return 0.5, 0.0
        X = feature_row[FEATURE_COLUMNS].values.reshape(1, -1)
        p_up = float(self._clf.predict(X)[0])
        exp_return = float(self._reg.predict(X)[0])
        return p_up, exp_return

    def save(self):
        if self._clf:
            clf_path = str(self.model_path)
            self._clf.save_model(clf_path)
            reg_path = str(self.model_path).replace(".txt", "_reg.txt")
            self._reg.save_model(reg_path)
            logger.info(f"Models saved: {clf_path}, {reg_path}")

    def load(self):
        clf_path = str(self.model_path)
        reg_path = str(self.model_path).replace(".txt", "_reg.txt")
        if Path(clf_path).exists() and Path(reg_path).exists():
            self._clf = lgb.Booster(model_file=clf_path)
            self._reg = lgb.Booster(model_file=reg_path)
            logger.info(f"Models loaded: {clf_path}, {reg_path}")
            return True
        logger.warning(f"Model files not found: {clf_path}")
        return False

    def is_loaded(self) -> bool:
        return self._clf is not None and self._reg is not None
