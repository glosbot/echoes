"""hello_box model: assembles the HelloBox component and declares the parameter schema."""

import base_model
import hello_box


def get_model_schema():
    """The parameter contract shared by the palette, the HTTP API and the tests."""
    return {
        "model_name": "Hello Box",
        "components": [{
            "id": "hello_box",
            "name": "Box and lid",
            "enabled_by_default": True,
            "param_key_enable": "enable_hello_box",
            "params": [
                {"key": "width", "label": "Width / mm", "type": "float",
                 "default": 60.0, "min": 20.0, "max": 200.0, "step": 1.0},
                {"key": "depth", "label": "Depth / mm", "type": "float",
                 "default": 40.0, "min": 20.0, "max": 200.0, "step": 1.0},
                {"key": "height", "label": "Height / mm", "type": "float",
                 "default": 30.0, "min": 10.0, "max": 100.0, "step": 1.0},
                {"key": "wall", "label": "Wall thickness / mm", "type": "float",
                 "default": 2.0, "min": 1.0, "max": 5.0, "step": 0.5},
                {"key": "lid_enabled", "label": "Build the lid", "type": "bool", "default": True},
                {"key": "lid_clearance", "label": "Lid clearance per side / mm", "type": "float",
                 "default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05},
            ],
        }],
    }


class HelloBoxModel(base_model.BaseModel):
    get_model_schema = staticmethod(get_model_schema)

    def build_artifact(self, params):
        values = dict(params) if isinstance(params, dict) else vars(params).copy()
        if not values.get("enable_hello_box", True):
            return True
        target, _is_assembly = self.start_generation("HelloBox")
        hello_box.HelloBox(target, **values).build()
        self.finish_generation()
        return True
