"""Cross-file validation of the final M3 pipeline; no refitting or test-driven tuning."""
from pathlib import Path
import argparse,hashlib,json
from decimal import Decimal,ROUND_HALF_UP
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss,average_precision_score,roc_auc_score,accuracy_score,precision_score,recall_score,f1_score,confusion_matrix

def sha256(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def validate(r):
 e=r/'outputs/final_m3';t=e/'tables';part=r/'data/modeling_partitions';checks={}
 protocol=json.loads((e/'analysis_protocol.json').read_text());assert sha256(r/'data/olist_orders_merged.csv')==protocol['input_sha256']
 d=pd.read_csv(r/'data/olist_orders_merged.csv');assert d.shape==(99441,77) and d.order_id.is_unique
 checks['original_merged_bytes_and_99441_by_77_shape']=True
 train=pd.read_csv(part/'train.csv');test=pd.read_csv(part/'test.csv');assign=pd.read_csv(part/'split_assignments.csv')
 assert len(train)==76657 and len(test)==19164 and len(assign)==95821
 assert all(f.order_id.is_unique for f in [train,test,assign])
 assert not set(train.order_id)&set(test.order_id) and not set(train.customer_group)&set(test.customer_group)
 assert set(train.order_id)==set(assign.loc[assign.partition.eq('train'),'order_id'])
 assert set(test.order_id)==set(assign.loc[assign.partition.eq('test'),'order_id'])
 assert train.y.sum()==9816 and test.y.sum()==2454
 for f in [train,test]:
  assert set(pd.to_datetime(f.order_purchase_timestamp).dt.year)=={2016,2017,2018}
  assert f.y.eq(f.review_score_latest.le(2).astype(int)).all()
  src=d.set_index('order_id').loc[f.order_id]
  np.testing.assert_array_equal(f.y,src.review_score_latest.le(2).astype(int))
 checks['all_years_exact_membership_and_no_order_or_customer_overlap']=True
 folds=pd.read_csv(t/'inner_cv_partition_audit.csv');oof=pd.read_csv(e/'training_oof_predictions.csv')
 assert len(folds)==5 and folds.customer_overlap.eq(0).all() and folds.validation_orders.sum()==len(train)
 assert len(oof)==len(train) and oof.order_id.is_unique and set(oof.order_id)==set(train.order_id)
 assert set(oof.inner_validation_fold)=={1,2,3,4,5}
 joined=assign[assign.partition.eq('train')].set_index('order_id').loc[oof.order_id]
 assert np.array_equal(joined.inner_validation_fold.to_numpy(),oof.inner_validation_fold.to_numpy())
 groups=train.set_index('order_id').loc[oof.order_id,'customer_group'].to_numpy()
 assert pd.DataFrame({'customer':groups,'fold':oof.inner_validation_fold}).groupby('customer').fold.nunique().max()==1
 checks['five_customer_grouped_CV_folds_cover_training_only']=True
 cv=pd.read_csv(t/'tuning_fold_metrics.csv');rank=pd.read_csv(t/'tuning_summary.csv');assert len(cv)==70 and len(rank)==14 and cv.converged.all()
 for row in rank.itertuples(index=False):
  g=cv[cv.configuration.eq(row.configuration)];assert len(g)==5 and g.orders.sum()==len(train)
  assert abs(g.squared_error_sum.sum()/g.orders.sum()-row.pooled_brier)<1e-12
 best=rank.sort_values(['pooled_brier','weight_order','C']).iloc[0];spec=json.loads((e/'selected_configuration.json').read_text());assert best.configuration==spec['configuration'] and spec['C']==1000 and spec['class_weight'] is None
 assert abs(brier_score_loss(oof.y,oof.p_primary)-best.pooled_brier)<1e-12
 checks['all_14_configurations_70_fits_and_training_only_selection']=True
 coef=pd.read_csv(t/'primary_coefficients.csv');intercept=json.loads((e/'primary_intercept.json').read_text())['intercept'];cols=list(coef.term)
 np.testing.assert_allclose(train[cols].median(),coef.imputation_median,atol=1e-10,rtol=1e-10)
 np.testing.assert_allclose(train[cols].mean(),coef.scaler_mean,atol=1e-10,rtol=1e-10)
 np.testing.assert_allclose(train[cols].std(ddof=0),coef.scaler_scale,atol=1e-10,rtol=1e-10)
 x=test[cols].to_numpy(float);x=np.where(np.isnan(x),coef.imputation_median.to_numpy(),x);z=(x-coef.scaler_mean.to_numpy())/coef.scaler_scale.to_numpy();lp=intercept+z@coef.coefficient_per_training_SD.to_numpy();p=1/(1+np.exp(-lp))
 pred=pd.read_csv(e/'test_predictions.csv');assert pred.order_id.is_unique and set(pred.order_id)==set(test.order_id)
 saved=pred.set_index('order_id').loc[test.order_id,'p_primary'];np.testing.assert_allclose(p,saved,atol=1e-12,rtol=1e-12)
 assert pred.p_primary.between(0,1).all();np.testing.assert_allclose(pred.p_baseline,train.y.mean(),atol=1e-12,rtol=0)
 checks['training_only_preprocessing_and_independent_prediction_reconstruction']=True
 metrics=pd.read_csv(t/'performance_metrics.csv')
 for row in metrics.itertuples(index=False):
  f=oof if row.partition=='training_OOF' else pred;prob=f.p_primary if row.model=='primary' else f.p_baseline
  for key,fn in [('brier',brier_score_loss),('AP',average_precision_score),('ROC_AUC',roc_auc_score)]:assert abs(getattr(row,key)-fn(f.y,prob))<1e-12
 checks['all_OOF_and_test_probability_metrics_recomputed']=True
 threshold=json.loads((e/'selected_threshold.json').read_text())['threshold'];vals=[]
 for v in np.round(np.arange(.05,.951,.01),2):vals.append((f1_score(oof.y,oof.p_primary>=v),v))
 assert max(vals)[1]==threshold==.24
 cl=pd.read_csv(t/'test_classification.csv')
 for row in cl.itertuples(index=False):
  prob=pred.p_primary if row.model=='primary' else pred.p_baseline;yhat=prob>=row.threshold
  assert tuple(confusion_matrix(pred.y,yhat,labels=[0,1]).ravel())==(row.TN,row.FP,row.FN,row.TP)
  for key,fn in [('accuracy',accuracy_score),('precision',precision_score),('recall',recall_score),('F1',f1_score)]:
   value=fn(pred.y,yhat) if key=='accuracy' else fn(pred.y,yhat,zero_division=0)
   assert abs(getattr(row,key)-value)<1e-12
 checks['threshold_selected_on_training_OOF_and_test_confusion_matrices_recomputed']=True
 screen=pd.read_csv(e/'decision/tables/investigation_screen.csv');plan=pd.read_csv(e/'decision/planning_order_evidence.csv');assert set(plan.order_id)==set(pred.order_id) and len(plan)==len(pred)
 assert screen.orders.sum()==len(pred) and screen.selected.sum()==2
 assert screen.loc[screen.selected,'eligible'].all() and screen.loc[screen.orders.lt(100),'selected'].eq(False).all()
 assert screen.loc[screen.selected&screen.model_gap.abs().gt(.05),'probability_action_deferred'].all()
 checks['decision_population_capacity_support_and_risk_gap_deferral']=True
 money=json.loads((e/'money_reconciliation.json').read_text());assert money['comparable_orders']==98665 and money['discrepancies_over_one_cent_plus_epsilon']==303
 assert str(Decimal(str(money['unreviewed_delivered_freight_median_unrounded'])).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))=='18.25'
 checks['M2_money_reconciliation_and_explicit_rounding']=True
 hist=e/'historical_replay';h=json.loads((hist/'protocol.json').read_text());assert sha256(r/'data/raw/olist_order_reviews_dataset.csv')==h['raw_review_sha256']
 membership=pd.read_csv(hist/'historical_training_membership.csv');assert len(membership)==74550 and membership.order_id.is_unique
 for c in ['order_purchase_timestamp','order_delivered_customer_date','review_answer_timestamp']:assert pd.to_datetime(membership[c]).lt('2018-06-01').all()
 hp=pd.read_csv(hist/'historical_predictions.csv');assert len(hp)==18519 and not set(hp.order_id)&set(membership.order_id)
 checks['separate_historical_replay_source_and_point_in_time_eligibility']=True
 for pattern in ['12_*.ipynb','13_*.ipynb','14_*.ipynb']:
  paths=list((r/'notebooks').glob(pattern));assert len(paths)==1
  for c in json.loads(paths[0].read_text())['cells']:
   if c['cell_type']=='code':assert c['execution_count'] is not None and not any(o['output_type']=='error' for o in c['outputs'])
 checks['all_final_notebooks_executed_without_saved_errors']=True
 return {'status':'passed','checks':checks,'scope':'Verifies the frozen internal fitting/evaluation workflow and source identity. It does not certify absence of every conceivable project-level adaptation, external generalization, missing-outcome bias, joint dependence or causal effects.'}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--write-report',action='store_true');a=p.parse_args();report=validate(a.root)
 if a.write_report:(a.root/'verification_report.json').write_text(json.dumps(report,indent=2))
 print(json.dumps(report,indent=2))
