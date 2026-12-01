// fp16_mul_wide: 1024 fp16_mul lanes side by side, for the structured sets.
// Owner: DV. Testplan: src/fp16_mul/dv/README.md, "Harness".
//
// Lane l takes bits [16l+15 : 16l] of a, b and p, and connects fp16_mul's
// ports by name: .a(), .b() and .p() only. So `opendv lint fp16_mul_wide`
// fails if fp16_mul has a port more, a port less, or a port of another width
// or direction than [FMUL-1] gives.
module fp16_mul_wide (
  input  logic [16*1024-1:0] a,
  input  logic [16*1024-1:0] b,
  output logic [16*1024-1:0] p
);
  for (genvar l = 0; l < 1024; l++) begin : g_lane
    fp16_mul u_mul (
      .a(a[16*l +: 16]),
      .b(b[16*l +: 16]),
      .p(p[16*l +: 16])
    );
  end
endmodule
