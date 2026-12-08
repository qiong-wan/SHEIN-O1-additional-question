"""Observe completed margin assignments in memory; never edit main model files."""
import ast
import copy
import importlib
import inspect
import math
import textwrap

import numpy as np


def branch_label(config, condition=None):
    config = config or {}
    family = config.get('family')
    if family in ('text', 'text_boost') or config.get('text') or config.get('text_svd') or config.get('token_history'):
        return '属性文本与结构联合预测'
    if family == 'expert' and config.get('expert_key') in ('cate_code', 'shop_main_cate'):
        return '类目专用预测'
    if family == 'robust_history' or config.get('features', '').startswith('history'):
        return '商品与店铺历史联合预测'
    if family == 'neighbors':
        return '相似商品预测'
    if family == 'stacked':
        return '多模型联合预测'
    if condition and any(k in condition for k in ('cate_code', 'shop_main_cate', 'cate_group')):
        return '类目适用的综合预测'
    return '商品综合预测'


class AssignmentObserver(ast.NodeTransformer):
    def __init__(self, variable):
        self.variable = variable

    def visit_FunctionDef(self, node):
        # Nested fitting helpers do not update the query batch's decision path.
        return node

    def changes(self, target):
        if isinstance(target, (ast.Tuple, ast.List)):
            return any(self.changes(t) for t in target.elts)
        while isinstance(target, ast.Subscript):
            target = target.value
        return isinstance(target, ast.Name) and target.id == self.variable

    def observe(self, node, targets):
        if not any(self.changes(t) for t in targets):
            return node
        callback = ast.Expr(ast.Call(ast.Name('_assistant_margin_observer', ast.Load()),
                                    [ast.Name(self.variable, ast.Load()),
                                     ast.Call(ast.Name('locals', ast.Load()), [], [])], []))
        return [node, ast.copy_location(callback, node)]

    def visit_Assign(self, node):
        return self.observe(node, node.targets)

    def visit_AugAssign(self, node):
        return self.observe(node, [node.target])


class DecisionTrace:
    TARGETS = (('candidate_inference','predict_components','adjusted'),
               ('anchor_inference','compose_values','margin'),
               ('base_predict','compose','margin'),
               ('overlay','apply','margin'),
               ('legacy_predict','compose','m'))

    def __init__(self, count):
        self.count = count
        self.current = None
        self.events = []
        self.restores = []

    def record(self, values, label, stage, config=None, condition=None):
        values = np.asarray(values, dtype=float)
        if values.shape != (self.count,) or not np.isfinite(values).all():
            raise ValueError('Decision trace received an invalid margin array')
        before = np.zeros(self.count) if self.current is None else self.current
        delta = values-before
        if self.current is None or np.any(delta != 0):
            self.events.append(dict(label=label, stage=stage, before=before.copy(),
                                    after=values.copy(), delta=delta.copy(),
                                    config=copy.deepcopy(config or {}), condition=copy.deepcopy(condition or {})))
        self.current = values.copy()

    def observe(self, stage, values, state):
        rule = state.get('rule') or state.get('part') or {}
        source = rule.get('source') or {}
        config = rule.get('config') or source.get('config') or {}
        condition = rule.get('condition') or ({'shop_main_cate':state['cat']} if 'cat' in state else {})
        if self.current is None:
            label = '综合基础预测'
        elif stage == 'candidate_inference':
            label = '基础预测分组校正'
        elif 'checkpoint' in source:
            label = '前序决策结果融合'
        elif not config:
            label = '分组放行门槛校正' if rule else '综合预测衔接'
        else:
            label = branch_label(config, condition)
        self.record(values, label, stage, config, condition)

    def __enter__(self):
        # Each copy executes the original statements plus observation calls.
        # Restore every replaced in-process reference when leaving this context.
        modules = {name:importlib.import_module(name) for name,_,_ in self.TARGETS}
        originals = []
        replacements = {}
        for name, function, variable in self.TARGETS:
            module = modules[name]
            original = getattr(module, function)
            tree = ast.parse(textwrap.dedent(inspect.getsource(original)))
            transformer = AssignmentObserver(variable)
            body = []
            for statement in tree.body[0].body:
                result = transformer.visit(statement)
                body.extend(result if isinstance(result, list) else [result])
            tree.body[0].body = body
            ast.fix_missing_locations(tree)
            namespace = dict(module.__dict__)
            namespace['_assistant_margin_observer'] = lambda values,state,stage=name:self.observe(stage,values,state)
            exec(compile(tree, original.__code__.co_filename, 'exec'), namespace)
            wrapped = namespace[function]
            originals.append((module,function,original))
            replacements[original] = wrapped
        for module, name, original in originals:
            self.restores.append((module,name,original))
            setattr(module,name,replacements[original])
        # Update function imports and recursive apply references in copied globals.
        for wrapped in replacements.values():
            for key, value in list(wrapped.__globals__.items()):
                if inspect.isfunction(value) and value in replacements:
                    wrapped.__globals__[key] = replacements[value]
        self.replacements = replacements
        return self

    def function(self, original):
        return self.replacements.get(original, original)

    def __exit__(self, *exc):
        for module,name,original in reversed(self.restores):
            setattr(module,name,original)

    def explanations(self, final_margin):
        if self.current is None or not np.allclose(self.current,final_margin,rtol=0,atol=1e-12):
            raise ValueError('Decision trace does not reach final model margin')
        results=[]
        for i, margin in enumerate(final_margin):
            steps=[]
            for event in self.events:
                delta=float(event['delta'][i])
                if abs(delta)<1e-12:
                    continue
                steps.append({'label':event['label'],'stage':event['stage'],
                              'before':float(event['before'][i]),'after':float(event['after'][i]),
                              'delta':delta,'condition_fields':sorted(event['condition']),
                              'model_family':event['config'].get('family')})
            if not math.isclose(sum(s['delta'] for s in steps),float(margin),abs_tol=1e-9):
                raise ValueError('Decision trace contributions do not sum to final margin')
            negative=sorted((s for s in steps if s['delta']<0),key=lambda s:s['delta'])
            positive=sorted((s for s in steps if s['delta']>0),key=lambda s:-s['delta'])
            crossing=next((s for s in reversed(steps) if s['before']>=0>s['after']),None) if margin<0 else None
            lead=(negative if margin<0 else positive)
            summary=(lead[0]['label']+('是本次决策路径中下拉幅度最大的环节。' if margin<0 else '是本次决策路径中上拉幅度最大的环节。')) if lead else '最终边际达到放行门槛。'
            if crossing:
                summary+=f"{crossing['label']}使边际从{crossing['before']:.4f}变为{crossing['after']:.4f}，转为驳回。"
            results.append({'method':'decision_path_deltas','summary':summary,
                            'negative_factors':negative[:3],'positive_factors':positive[:2],
                            'decisive_step':crossing,'steps':steps,'final_margin':float(margin)})
        return results
