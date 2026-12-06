"""Research-only monotone log transform; never enabled as the default model.

Back-transforming a quantile is valid for monotone transforms. It is not a
mean forecast (Jensen's inequality), so this adapter rejects point-mean output.
"""
import numpy as np
import pandas as pd
from causal_model_scaling import CausalScaledRegressor,QUANTITY_FEATURES


class CausalLogQuantileRegressor(CausalScaledRegressor):
    def _transform(self,frame):
        transformed,scales=super()._transform(frame)
        for column in QUANTITY_FEATURES.intersection(self.features):
            if (transformed[column]<0).any():raise ValueError('Log demand features must be nonnegative')
            transformed[column]=np.log1p(transformed[column])
        return transformed,scales

    def fit(self,frame,target,**kwargs):
        self._is_fitted=False;transformed,scales=self._transform(frame)
        if isinstance(target,pd.Series) and not target.index.equals(frame.index):raise ValueError('Target index mismatch')
        values=np.asarray(target,dtype=float)
        if values.shape!=(len(frame),) or not np.isfinite(values).all() or (values<0).any():raise ValueError('Invalid nonnegative log targets')
        labels=pd.Series(np.log1p(values/scales),index=frame.index)
        self.base_model.fit(transformed,labels,**kwargs);self._is_fitted=True;return self

    def predict(self,frame,**kwargs):
        if kwargs.get('output_type')!='quantiles':raise ValueError('Log adapter supports quantiles only; inverse log is not the conditional mean')
        if not self._is_fitted:raise ValueError('Fit before prediction')
        transformed,scales=self._transform(frame)
        predictions=np.asarray(self.base_model.predict(transformed,**kwargs),dtype=float)
        if predictions.ndim!=2 or predictions.shape[0]!=len(frame):raise ValueError('Invalid quantile shape')
        with np.errstate(over='ignore',invalid='ignore'):result=np.expm1(predictions)*scales[:,None]
        if not np.isfinite(result).all():raise ValueError('Back-transformed quantile overflow')
        return result
