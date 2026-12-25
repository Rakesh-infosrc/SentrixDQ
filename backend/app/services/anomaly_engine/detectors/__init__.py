from abc import ABC, abstractmethod
from typing import Any, Dict, List
import pandas as pd

class AnomalyDetector(ABC):
    @abstractmethod
    def detect(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        Runs detection on the provided feature-rich dataframe.
        Returns a dictionary with score, status, and details.
        """
        pass
