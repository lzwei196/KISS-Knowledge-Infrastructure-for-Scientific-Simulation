% MARRMoT reference case: run m_01_collie1_1p_1s over the toolbox's example data (MARRMoT_example_data.mat)
% and print the anchors checked by run_reference.py. Mirrors User manual/Examples/workflow_example_1.m.
src = getenv('MARRMOT_SRC');
addpath(genpath(src));
load MARRMoT_example_data.mat
input_climatology.precip  = data_MARRMoT_examples.precipitation;
input_climatology.temp    = data_MARRMoT_examples.temperature;
input_climatology.pet     = data_MARRMoT_examples.potential_evapotranspiration;
input_climatology.delta_t = 1;
m = m_01_collie1_1p_1s();
m.theta = [1000];
m.input_climate = input_climatology;
m.solver_opts.resnorm_tolerance = 0.1;
m.solver_opts.resnorm_maxiter = 6;
m.S0 = [500];
[output_ex, output_in, output_ss, output_wb] = m.get_output();
Q = output_ex.Q(:);
obs = data_MARRMoT_examples.streamflow(:);
kge = of_KGE(obs, Q);
printf('N_STEPS %d\n', numel(Q));
printf('SUM_Q %.6f\n', sum(Q));
printf('MAX_Q %.6f\n', max(Q));
printf('SUM_EA %.6f\n', sum(output_ex.Ea));
printf('KGE %.6f\n', kge);
printf('WB %.6e\n', output_wb);
