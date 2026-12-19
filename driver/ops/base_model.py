"""
Base Model Class for Echoes Generators.
Provides robust component creation, entity tracking, and cleanup logic.
"""

import adsk.core, adsk.fusion, traceback, logging

# Per-timeline-entity attribute tagging in finish_generation costs one
# micro-transaction per entity (hundreds per build on a large model) and nothing in
# the driver reads the "Echoes_Gen"/"IsGenerated" attributes. So tagging is opt-in:
# skipped by default. A family that needs the persistence tags can set
# BaseModel.TAG_GENERATED_ENTITIES = True (or pass tag=True to finish_generation).
# Entity TRACKING (for cleanup) is unaffected - created_entities is always
# populated; only the attribute writes are gated.
class BaseModel:
    # Class-level flag so all families share the default; flip per-family if a
    # consumer of the tags is ever added.
    TAG_GENERATED_ENTITIES = False

    def __init__(self, root_comp):
        self.root_comp = root_comp
        self.app = adsk.core.Application.get()
        self.ui = self.app.userInterface
        self.logger = logging.getLogger('EchoesLogger')
        
        self.artifact_occ = None  # The main container (if Assembly Mode)
        self.created_entities = [] # Tracked entities (for Part Mode fallback)
        self.start_timeline_index = 0

    def start_generation(self, component_name: str):
        """
        Prepares for generation.
        1. Captures timeline start index.
        2. Attempts to create a new component (Assembly Mode).
        3. Falls back to Root Component (Part Mode).
        Returns: (target_component, is_assembly_mode)
        """
        # Clean slate before each generation
        self.clear_all()
        
        design = self.root_comp.parentDesign
        try:
            if hasattr(design, 'designIntent') and design.designIntent == 0:
                design.designIntent = 1
        except:
            pass
            
        if design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
            self.start_timeline_index = design.timeline.count
        else:
            self.start_timeline_index = 0
        
        # Reset tracking
        self.artifact_occ = None
        self.created_entities = []
        
        target_comp = self.root_comp
        is_assembly = False
        
        # Try Assembly Mode
        if self.root_comp.occurrences is not None:
            try:
                trans = adsk.core.Matrix3D.create()
                self.artifact_occ = self.root_comp.occurrences.addNewComponent(trans)
                self.artifact_occ.component.name = component_name
                target_comp = self.artifact_occ.component
                is_assembly = True
                self.logger.info(f"Model: Created component '{component_name}' (Assembly Mode).")
            except Exception as e:
                # Fallback to Part Mode
                self.logger.info(f"Model: Failed to create component '{component_name}', using Root (Part Mode). Error: {e}")
                target_comp = self.root_comp
                self.artifact_occ = None
                is_assembly = False
        else:
            self.logger.info(f"Model: Root has no occurrences, using Root (Part Mode).")
            
        return target_comp, is_assembly

    def finish_generation(self, tag=None):
        """
        Finalizes generation.
        Captures all entities created since start_generation for cleanup.

        Attribute tagging (Echoes_Gen/IsGenerated) is opt-in: it is
        skipped by default because nothing reads the tags, and it costs about one
        micro-transaction per timeline entity. Pass
        `tag=True` (or set BaseModel.TAG_GENERATED_ENTITIES = True) to restore it.
        Entity TRACKING is always done — only the attribute writes are gated.
        """
        do_tag = self.TAG_GENERATED_ENTITIES if tag is None else bool(tag)
        try:
            design = self.root_comp.parentDesign
            if design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
                timeline = design.timeline
                end_index = timeline.count

                self.created_entities = []

                for i in range(self.start_timeline_index, end_index):
                    try:
                        item = timeline.item(i)
                        if item and item.entity:
                            self.created_entities.append(item.entity)
                            # Tag for persistence (opt-out: skipped by default).
                            if do_tag:
                                try:
                                    if hasattr(item.entity, 'attributes'):
                                        item.entity.attributes.add("Echoes_Gen", "IsGenerated", "True")
                                except:
                                    pass
                    except:
                        pass  # Some timeline items (e.g. removeFeatures) throw on .entity access

                self.logger.info(
                    f"Model: Generation finished. Tracked {len(self.created_entities)} "
                    f"entities (tagged={do_tag}).")
            else:
                self.logger.info("Model: Generation finished (Direct Mode - No Timeline Tracking).")
        except Exception as e:
            self.logger.error(f"Model: Finish generation failed: {e}")

    def clear_all(self):
        """Nuclear clean slate: delete everything.

        Fast path: delete every artifact OCCURRENCE FIRST. An
        occurrence owns ALL of its child component's features/bodies/sketches,
        and deleting the occurrence removes them
        in ONE transaction instead of one deleteMe() call per entity in the
        timeline sweep. The timeline sweep in step 3 then only mops up whatever
        was built directly in the ROOT component (usually nothing for the
        occurrence-based families) — so it iterates a near-empty timeline. The end
        state is unchanged: 0 occurrences, 0 bodies, 0 sketches.
        """
        try:
            self.logger.info("Model: Clearing (clean slate)...")
            design = self.root_comp.parentDesign

            # 1. Delete artifact occurrence if in Assembly Mode
            if self.artifact_occ and self.artifact_occ.isValid:
                try:
                    self.artifact_occ.deleteMe()
                except: pass
                self.artifact_occ = None

            # 2. Delete all occurrences FIRST (one transaction each removes the
            #    occurrence AND all its child component's features/bodies/sketches).
            occ_del = 0
            if self.root_comp.occurrences:
                for i in range(self.root_comp.occurrences.count - 1, -1, -1):
                    try:
                        self.root_comp.occurrences.item(i).deleteMe()
                        occ_del += 1
                    except: pass
            if occ_del:
                self.logger.info(f"Model: Deleted {occ_del} occurrence(s) (child features removed with them).")

            # 3. Delete all timeline features in reverse (parametric mode). After
            #    step 2 this is only the ROOT-component leftovers — a near-empty
            #    sweep for occurrence-based families, so it stays cheap.
            if design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
                timeline = design.timeline
                del_count = 0
                for i in range(timeline.count - 1, -1, -1):
                    try:
                        item = timeline.item(i)
                        if item and item.entity:
                            item.entity.deleteMe()
                            del_count += 1
                    except: pass
                self.logger.info(f"Model: Deleted {del_count} timeline features.")
            
            # 4. Delete any remaining bodies (catches anything timeline missed)
            if self.root_comp.bRepBodies:
                for i in range(self.root_comp.bRepBodies.count - 1, -1, -1):
                    try:
                        self.root_comp.bRepBodies.item(i).deleteMe()
                    except: pass
            
            # 5. Delete any remaining sketches
            if self.root_comp.sketches:
                for i in range(self.root_comp.sketches.count - 1, -1, -1):
                    try:
                        self.root_comp.sketches.item(i).deleteMe()
                    except: pass
            
            # Reset tracking
            self.created_entities = []
            
            self.logger.info("Model: Clear complete.")
            return True
            
        except Exception as e:
            self.logger.error(f"Model: Clear failed: {traceback.format_exc()}")
            return False
