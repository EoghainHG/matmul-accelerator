module memory_dual_port #(
    parameter WIDTH=16, SIZE=64,
    localparam LOGSIZE=$clog2(SIZE)
)(
    input [WIDTH-1:0] data_in,
    output logic [WIDTH-1:0] data_out,
    input [LOGSIZE-1:0] write_addr, read_addr,
    input clk, wr_en
);

    logic [SIZE-1:0][WIDTH-1:0] mem;

    always_ff @(posedge clk) begin
        data_out <= mem[read_addr];
        if (wr_en) begin
            mem[write_addr] <= data_in;
            if (read_addr == write_addr)
                data_out <= data_in;
        end
    end
endmodule

module fifo_out #(
    parameter OUTW = 48,
    parameter DEPTH = 17,
    localparam LOGDEPTH = $clog2(DEPTH)
)(
    input clk,
    input reset,
    input [OUTW-1:0] data_in,
    input wr_en,
    output logic [$clog2(DEPTH+1)-1:0] capacity,
    output logic [OUTW-1:0] AXIS_TDATA,
    output logic AXIS_TVALID,
    input AXIS_TREADY
);
    logic unsigned [LOGDEPTH-1:0] wr_addr, rd_addr, tail;

    memory_dual_port #(OUTW, DEPTH) myMemInst(
		.clk(clk), 
		.data_in(data_in), 
		.data_out(AXIS_TDATA), 
		.write_addr(wr_addr), 
		.read_addr(rd_addr), 
		.wr_en(wr_en)
	);
    

    // logic for head
    always_ff @(posedge clk) begin
        if (reset == 1) 
            wr_addr <= 0;                                // synchronous reset
        else if (wr_en == 1 && capacity > 0) begin       // check if write is enabled and there is space to write
            if (wr_addr == DEPTH-1)                      // if it is at the maximum, reset it back to 0           
                wr_addr <= 0;
            else
                wr_addr <= wr_addr + 1;                  // if the write address is not at the maximum, increment                         
        end
    end

    // logic for tail
    always_ff @(posedge clk) begin
        if (reset == 1) 
            tail <= 0;                   // synchronous reset
        else if (AXIS_TREADY == 1 && capacity < DEPTH) begin // check if read is enabled and there is space to read
            if (tail == DEPTH-1)         // if it is at the maximum, reset it back to 0
                tail <= 0;
            else
                tail <= tail + 1;        // if the tail is not at the maximum, increment
        end              
    end

    // combinational logic for giving tail to read address
    always_comb begin
        if (AXIS_TREADY == 1 && capacity < DEPTH) begin
            if (tail == DEPTH-1)       // if the read address is not at the maximum, increment
                rd_addr = 0;
            else
                rd_addr = tail + 1;       // if it is at the maximum, reset it back to 0       
        end
        else 
            rd_addr = tail;               // if read is not enabled, read address gets tail
    end

    // logic for AXIS_TVALID
    always_comb begin
        if (capacity < DEPTH)
            AXIS_TVALID = 1;
        else
            AXIS_TVALID = 0;
    end

    // logic for capacity
    always_ff @(posedge clk) begin
        if (reset == 1) 
            capacity <= DEPTH;            // synchronous reset
        else begin
            if (AXIS_TREADY == 0 && wr_en == 0) 
				capacity <= capacity;		
			else if (AXIS_TREADY == 1 && wr_en == 1 && capacity < DEPTH) 
				capacity <= capacity;		
            else if (AXIS_TREADY == 1 && capacity < DEPTH) 
				capacity <= capacity + 1;
			else if (wr_en == 1 && capacity > 0)
				capacity <= capacity - 1;		
        end
    end

endmodule

