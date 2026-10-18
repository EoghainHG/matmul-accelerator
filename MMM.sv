module MMM #(
        parameter INW = 12,
        parameter OUTW = 32,
        parameter M = 7,
        parameter N = 9,
        parameter MAXK = 8,
        localparam K_BITS = $clog2(MAXK+1),
        localparam A_ADDR_BITS = $clog2(M*MAXK), // local parameters for getting the sizes of A and B read addresses. 
        localparam B_ADDR_BITS = $clog2(MAXK*N)
    )(
        input clk,
        input reset,
        input [INW-1:0] INPUT_TDATA,
        input INPUT_TVALID,
        input [K_BITS:0] INPUT_TUSER,
        output INPUT_TREADY,
        output [OUTW-1:0] OUTPUT_TDATA,
        output OUTPUT_TVALID,
        input OUTPUT_TREADY
    );
    logic [$clog2(M)-1:0] m;  // for status report. Did not have the size of m and n as counters that caused an issue becoz of which I always stayed in the compute
    logic [$clog2(N)-1:0] n; 
    logic [K_BITS-1:0] k; // these are the iterators/ counters that help us to calculate A and B read address

    logic loaded; // signal that tells if the matrices were loaded. Internal signal to the MMM unit. 
    logic comfin; // compute finished internal signal for the MMM unit. 
    logic [K_BITS-1:0] K; // Number of cols in the first matrix of the number of rows in the second matrix. 
    logic [A_ADDR_BITS-1:0] A_addr; 
    logic [B_ADDR_BITS-1:0] B_addr; // read address inputs to the memories that are connected to the address ports
    logic [INW-1:0] A_data; 
    logic [INW-1:0] B_data; // data that goes from the mem to the mac unit. 
    logic valid_input; 
    logic clear_acc; // internal signals that connect to the MAC unit. 
    logic [OUTW-1:0] mac_out; 
    logic fifo_wr_en; 
    logic [$clog2(N+1)-1:0] cap; // capacity of the fifo of size N
    logic wr1; 
    logic wr2; 


    input_mems #(INW,M, N, MAXK) matrixMems(.clk(clk), .reset(reset), .AXIS_TDATA(INPUT_TDATA), .AXIS_TVALID(INPUT_TVALID), .AXIS_TUSER(INPUT_TUSER), .AXIS_TREADY(INPUT_TREADY), .matrices_loaded(loaded), .compute_finished(comfin), .K(K), .A_read_addr(A_addr), .B_read_addr(B_addr), .A_data(A_data), .B_data(B_data)); 
    mac_pipe #(INW, OUTW) mac(.clk(clk), .reset(reset), .clear_acc(clear_acc), .valid_input(valid_input), .out(mac_out), .in0(A_data), .in1(B_data)); 
    fifo_out #(OUTW, N) fifo(.clk(clk), .reset(reset), .data_in(mac_out), .wr_en(fifo_wr_en), .capacity(cap), .AXIS_TDATA(OUTPUT_TDATA), .AXIS_TVALID(OUTPUT_TVALID), .AXIS_TREADY(OUTPUT_TREADY));// The depth of our fifo is going to be N therefore the Depth parameter in our case is the size of a row. 
    
    enum{mem, compute, outfifo} present, next; // three states being used for the FSM representing the composite elements of the multiplier

    //next state logic 
    always_comb begin 
        comfin = 0; 
        wr1 = 0; 
        A_addr = m * K + k; 
        B_addr = N * k + n; 
        next = mem; // this is when a reset hasn't been asserted yet so we're not in any state. 
        if (present == mem) begin 
            wr1= 0;
            comfin = 0; 
            //valid_input = 0; 
            // m=0; 
            // n=0; 
            // k=0; 
            //clear_acc = 1; // clear the accumulator in the mac when we are loading memories so that we it can be used for the new computations once the new memories are loaded. 
            if (loaded == 1) begin 
                next = compute; 
            end 
            else begin 
                next = mem; // stay in this state until the memories are loaded. 
            end 
        end

        if (present == compute) begin 
            wr1 = 0;
            //clear_acc = 0; // set the clear accumulate to zero 
            A_addr = m * K + k; 
            B_addr = N * k + n; 
            //valid_input = 0; // cuz you wanna keep computing in this state. 
            if (k == K) begin 
                //valid_input = 0;
                next = outfifo; 
            end 
            else begin 
                //valid_input = 1; 
                next = compute; // stay in compute as long as you haven't parsed one full row for A/ col for B.  
            end  
        end  

        if (present == outfifo) begin 
            //valid_input = 0; 
            //
            if (cap > 0) begin // if there are elements in the fifo then enable the write enable and go to the next state. 
                wr1 = 1; 
                if (m == M-1 && n == N-1) begin // all rows and cols have been computed. 
                    next = mem; 
                    //clear_acc = 1; // clear the accumulate reg for new computations after writing to the fifo. 
                    comfin = 1; 
                end
                else begin 
                    next = compute; 
                    //clear_acc = 1;
                end 
            end
            else begin 
                next = outfifo; 
            end 
        end
    end 

    //valid input logic 
    always_ff @(posedge clk) begin 
        if (present == compute && k < K) begin 
            valid_input <= 1; 
        end 
        else begin 
            valid_input <= 0; 
        end 
    end 

    // fifo _ wr _ en logic 
    always_ff @(posedge clk) begin 
        fifo_wr_en <= wr1;
        clear_acc <= wr1; 
        //if(present == outfifo)
    end


    // k logic // the innermost iterator for the for loop in the pseudocode. 
    always_ff @(posedge clk) begin 
        if (present != next) begin  //****** MAY NEED THIS. 
            k <= 0; 
        end 
        else if(present == compute && k < K) begin 
            k <= k + 1; // increment the counter in every cycle
        end; 
        if(present == mem) begin 
            k <= 0; 
        end 
    end 

    // m and n logic. m represents the number of rows and n reps the number of cols. 
    always_ff @(posedge clk) begin 
        if(present == outfifo && next == compute) begin  // only change the values of these when you're going to compute state so you know that the value already has been written 
            n <= n + 1; 
            if (n == N-1) begin 
                m <= m + 1; 
                n <= 0; 
            end
        end
        if (present == mem) begin 
            m <= 0; 
            n <= 0; 
        end 
    end 

    // state registers 
    always_ff @(posedge clk) begin 
        if (reset == 1) begin 
            present <= mem; // whenever reset is asserted go to the first state and load memories.
            // m <= 0; 
            // n <= 0; 
            // k <= 0; 
        end 
        else begin 
            present <= next; 
        end 
    end 


endmodule