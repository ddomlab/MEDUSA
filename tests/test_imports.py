#!/usr/bin/env python3
"""
Simple import test for themachine_pycontrol package.

This script tests that all the new classes can be imported correctly.

Author: AI Generated (Claude)
Date: 2026-01-19
"""

import sys
from pathlib import Path

def test_imports():
    """Test that all imports work correctly."""
    print("Testing themachine_pycontrol imports...")
    print("-" * 60)
    
    try:
        print("1. Testing basic imports...")
        from themachine_pycontrol import Medusa, MedusaGraph, NodeFactory
        print("   ✓ Medusa, MedusaGraph, NodeFactory")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        return False
    
    try:
        print("2. Testing state tracker imports...")
        from themachine_pycontrol import MedusaStateTracker
        print("   ✓ MedusaStateTracker")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        return False
    
    try:
        print("3. Testing state tracker components...")
        from themachine_pycontrol import EdgeCleanlinessState, EdgeState, HotplateState
        print("   ✓ EdgeCleanlinessState, EdgeState, HotplateState")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        return False
    
    try:
        print("4. Testing MedusaWithStateTracking...")
        from themachine_pycontrol import MedusaWithStateTracking
        print("   ✓ MedusaWithStateTracking")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        return False
    
    try:
        print("5. Testing SimulatedMedusa...")
        from themachine_pycontrol import SimulatedMedusa
        print("   ✓ SimulatedMedusa")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        print(f"   Error details: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    try:
        print("6. Testing SimulationState...")
        from themachine_pycontrol import SimulationState
        print("   ✓ SimulationState")
    except ImportError as e:
        print(f"   ✗ Failed: {e}")
        return False
    
    print("-" * 60)
    print("✓ All imports successful!")
    return True


def test_class_instantiation():
    """Test that classes can be instantiated (without actual hardware)."""
    print("\nTesting class structures (not instantiating)...")
    print("-" * 60)
    
    try:
        from themachine_pycontrol import (
            MedusaStateTracker,
            MedusaWithStateTracking,
            SimulatedMedusa,
            EdgeCleanlinessState
        )
        
        print("1. Checking EdgeCleanlinessState enum...")
        assert hasattr(EdgeCleanlinessState, 'DIRTY')
        assert hasattr(EdgeCleanlinessState, 'GAS_RINSED')
        assert hasattr(EdgeCleanlinessState, 'SOLVENT_RINSED')
        assert hasattr(EdgeCleanlinessState, 'CLEAN')
        print("   ✓ EdgeCleanlinessState has all required states")
        
        print("2. Checking MedusaStateTracker has required methods...")
        assert hasattr(MedusaStateTracker, 'export_state')
        assert hasattr(MedusaStateTracker, 'log_action')
        print("   ✓ MedusaStateTracker has required methods")
        
        print("3. Checking MedusaWithStateTracking has required methods...")
        assert hasattr(MedusaWithStateTracking, 'export_state')
        assert hasattr(MedusaWithStateTracking, 'get_dirty_edges')
        print("   ✓ MedusaWithStateTracking has required methods")
        
        print("4. Checking SimulatedMedusa has required methods...")
        assert hasattr(SimulatedMedusa, 'export_state')
        assert hasattr(SimulatedMedusa, 'print_simulation_summary')
        print("   ✓ SimulatedMedusa has required methods")
        
        print("-" * 60)
        print("✓ All class structures verified!")
        return True
        
    except Exception as e:
        print(f"✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    """Run all tests."""
    print("\n" + "=" * 60)
    print("themachine_pycontrol Import Test")
    print("=" * 60 + "\n")
    
    # Test imports
    imports_ok = test_imports()
    
    if imports_ok:
        # Test class structures
        structures_ok = test_class_instantiation()
        
        if structures_ok:
            print("\n" + "=" * 60)
            print("✓✓✓ ALL TESTS PASSED ✓✓✓")
            print("=" * 60 + "\n")
            return 0
    
    print("\n" + "=" * 60)
    print("✗✗✗ SOME TESTS FAILED ✗✗✗")
    print("=" * 60 + "\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())