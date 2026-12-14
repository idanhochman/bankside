# Builds ANEMOS's own pseudo-channel simulator (pim-cores), DV's layout
# probe and DV's probe testbench from an unchanged ANEMOS checkout. Called by fetch_build.sh, which sets
# the variables below; see src/top/dv/doc/anemos_build.md.
#
#   make -f anemos.mk -C <build dir> ANEMOS=<checkout> HERE=<this folder>
#
# Why not ANEMOS's own build/makefile: it compiles with -std=c++11, and links
# only against a SystemC built for C++11 (SystemC checks this at link time,
# through sc_api_version_2_3_4_cxx<std>). A SystemC built for C++17, such as
# Ubuntu's libsystemc-dev 2.3.4, needs every object compiled for C++17. This
# file builds the same sources with the same flags as ANEMOS's makefile, except
# the -std, which is CXXSTD (default c++17). [bankside]
#
# The sources are what pim-cores needs: every file of src/, and the
# pseudo-channel testbench (pch_main, pch_driver, pch_monitor). ANEMOS's
# makefile also links the other units' drivers and monitors (cu_, fpu_, id_,
# imc_); none of them is reachable from pch_main's sc_main. [bankside]

ANEMOS   ?= $(error ANEMOS is not set: the ANEMOS checkout)
HERE     ?= $(error HERE is not set: src/top/dv/anemos)
CXX      ?= g++
CXXSTD   ?= c++17
SYSTEMC_HOME ?=

comma    := ,
SC_LIBDIR := $(if $(SYSTEMC_HOME),$(firstword $(wildcard $(SYSTEMC_HOME)/lib-linux64 $(SYSTEMC_HOME)/lib64 $(SYSTEMC_HOME)/lib)))
SC_INC   := $(if $(SYSTEMC_HOME),-I$(SYSTEMC_HOME)/include)
SC_LIB   := $(if $(SC_LIBDIR),-L$(SC_LIBDIR) -Wl$(comma)-rpath$(comma)$(SC_LIBDIR))

# ANEMOS's makefile: -O0 -g3 -Wall -fmessage-length=0 -std=c++11
FLAGS    := -O0 -g3 -Wall -fmessage-length=0 -std=$(CXXSTD) $(SC_INC) -MMD -MP

CORE_SRC := $(sort $(wildcard $(ANEMOS)/src/*.cpp))
TB_SRC   := $(ANEMOS)/src/tb/pch_main.cpp $(ANEMOS)/src/tb/pch_driver.cpp $(ANEMOS)/src/tb/pch_monitor.cpp
CORE_OBJ := $(patsubst $(ANEMOS)/src/%.cpp,obj/%.o,$(CORE_SRC))
TB_OBJ   := $(patsubst $(ANEMOS)/src/tb/%.cpp,obj/tb/%.o,$(TB_SRC))

all: pim-cores layout probe_tb

pim-cores: $(CORE_OBJ) $(TB_OBJ)
	$(CXX) -o $@ $^ $(SC_LIB) -lsystemc

# DV's probe: prints the ANEMOS constants the command streams are built from.
layout: $(HERE)/layout.cpp
	$(CXX) $(FLAGS) -I$(ANEMOS)/src -o $@ $< $(SC_LIB) -lsystemc

# DV's probe testbench (#116): pim-cores with DV's reset control in front of
# the unit's rst; links ANEMOS's unit and its pch_driver, unchanged.
probe_tb: $(HERE)/probes/probe_tb.cpp $(CORE_OBJ) obj/tb/pch_driver.o
	$(CXX) $(FLAGS) -I$(ANEMOS)/src -I$(ANEMOS)/src/tb -c -o obj/probe_tb.o $<
	$(CXX) -o $@ obj/probe_tb.o $(CORE_OBJ) obj/tb/pch_driver.o $(SC_LIB) -lsystemc

obj/%.o: $(ANEMOS)/src/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(FLAGS) -c -o $@ $<

obj/tb/%.o: $(ANEMOS)/src/tb/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(FLAGS) -c -o $@ $<

-include $(CORE_OBJ:.o=.d) $(TB_OBJ:.o=.d)

.PHONY: all
