The pattern is clear. Here's how to run your existing graph file in simulation:

Minimal approach — replace your normal Medusa.from_json(...) call with:


from medusa.sim import MedusaSimulationEnvironment

sim_env = MedusaSimulationEnvironment()
medusa = sim_env.build_medusa("path/to/your_graph.json")
SimulationNodeFactory intercepts node construction and substitutes simulated drivers for real hardware automatically, based on whatever drivers are registered in the context.

If your graph uses specific hardware, you need to register simulators for those driver types first:


from medusa.sim import MedusaSimulationEnvironment, register_all_supported_simulators

sim_env = MedusaSimulationEnvironment()
register_all_supported_simulators(sim_env.context)   # covers pumps, valves, hotplates, etc.

medusa = sim_env.build_medusa("path/to/your_graph.json")
Or use the convenience builder:

from medusa.sim import build_sim_environment

sim_env = build_sim_environment(profile="all_supported")
medusa = sim_env.build_medusa("path/to/your_graph.json")
Inspecting what happened after a run:


snapshot = sim_env.snapshot()
print(snapshot["events"])   # logged sim events
The defaults_dir parameter on build_medusa is optional — only needed if your graph relies on non-default workflow configs (the test uses "medusa.sim.defaults" for a sim-specific defaults package).
