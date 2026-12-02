// fp16_add_wide: 1024 fp16_add lanes side by side, for the structured sets.
// Owner: DV. Testplan: src/fp16_add/dv/README.md, "Harness".
//
// Lane l takes bits [16l+15 : 16l] of a, b and s, and connects fp16_add's
// ports by name: .a(), .b() and .s() only. So `opendv lint fp16_add_wide`
// fails if fp16_add has a port more (a clock, a subtract input, a flag), a
// port less, or a port of another width or direction than [FADD-1] gives.
module fp16_add_wide (
  input  logic [16*1024-1:0] a,
  input  logic [16*1024-1:0] b,
  output logic [16*1024-1:0] s
);
  for (genvar l = 0; l < 1024; l++) begin : g_lane
    fp16_add u_add (
      .a(a[16*l +: 16]),
      .b(b[16*l +: 16]),
      .s(s[16*l +: 16])
    );
  end
endmodule
