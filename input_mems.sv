
/*

We can only input data to the memory modules when both AXIS T 
ready and axis T valid are one. In case either one of them is 
one. In case either one of them isnot 1 the data cant be inputted 
to the memory module. 

FSM with the following states : input A matrix, input B matrix, matrices loaded. 

synchronous reset. Clk is the highest priority signal 

We need two counters to make sure that A and B are read completely. Cuz the value of these counters would help us determine when to go to the next state. 
The first counter can potentially be reused. So may not need the second one. If state A then count up to Num A and if state B count up to Num B. 
*/

module memory #(
    parameter WIDTH=16, SIZE=64,
    localparam LOGSIZE=$clog2(SIZE)
    )(
    input [WIDTH-1:0] data_in,
    output logic [WIDTH-1:0] data_out,
    input [LOGSIZE-1:0] addr,
    input clk, wr_en
    );
    logic [SIZE-1:0][WIDTH-1:0] mem;
    always_ff @(posedge clk) begin
    data_out <= mem[addr];
    if (wr_en)
    mem[addr] <= data_in;
    end
endmodule

module input_mems #(
    parameter INW = 24,
    parameter M = 5,
    parameter N = 4,
    parameter MAXK = 6,
    localparam K_BITS = $clog2(MAXK+1),
    localparam A_ADDR_BITS = $clog2(M*MAXK),
    localparam B_ADDR_BITS = $clog2(MAXK*N)
    )(
    input clk, reset,
    input [INW-1:0] AXIS_TDATA,
    input AXIS_TVALID,
    input [K_BITS:0] AXIS_TUSER,
    output logic AXIS_TREADY,
    output logic matrices_loaded,
    input compute_finished,
    output logic [K_BITS-1:0] K,
    input [A_ADDR_BITS-1:0] A_read_addr,
    output logic signed [INW-1:0] A_data,
    input [B_ADDR_BITS-1:0] B_read_addr,
    output logic signed [INW-1:0] B_data
    );

    logic [$clog2(MAXK+1)-1:0] TUSER_K; // T_user K is the value of K that is extracted for AXIS_TUSER. This is because we are trying to implement the functionality that allows us to reuse matrix A. 
    assign TUSER_K = AXIS_TUSER[$clog2(MAXK+1):1]; 
    logic newA; 
    assign newA = AXIS_TUSER[0];// new A allows us to know if we are going to reuse the first matrix. 
    logic A_wr_en, B_wr_en; // write enables for A matrix and B matrix respectively. 
    logic [A_ADDR_BITS-1:0] count; // just thinking about using this as the counter instead of making a whole new moduel for it. 
    logic [B_ADDR_BITS-1:0] countB; // just use two counters kinda avoids all the confusion
    logic [A_ADDR_BITS-1:0] addrA ;
    logic [B_ADDR_BITS-1:0] addrB ;
    memory #(INW,M*MAXK) memA(.data_in(AXIS_TDATA), .data_out(A_data), .addr(addrA), .clk(clk), .wr_en(A_wr_en)); // A read address is being used as an address to both read and write. 
    memory #(INW,N*MAXK) memB(.data_in(AXIS_TDATA), .data_out(B_data), .addr(addrB), .clk(clk), .wr_en(B_wr_en)); // initialization of memory modules for A and B matrices.


    enum{start, matrixA, matrixB, loaded} present, next; // initializing states and variables that take those values.  The start state is only used in case of resets and when we're not recieving any values. 

    //Next state logic 
    always_comb begin
        next = start;
        B_wr_en = 0;
        A_wr_en = 0;
        matrices_loaded = 0;  
        AXIS_TREADY = 0; 
        //A_wr_en = 0; 

        if (present == start) begin
            A_wr_en = 0; 
            B_wr_en = 0; 
            matrices_loaded = 0; 
            AXIS_TREADY = 1; // you are ready to take an input. So make ready =1. 
            if (AXIS_TVALID == 1 && newA == 1) begin 
                next = matrixA; // you can only go to state A from start. 
                A_wr_en = 1; // set the write enable for A to 1 so that we can write to the A memory. 
                B_wr_en = 0; 
            end 
            else if (AXIS_TVALID == 1 && newA == 0) begin
                next = matrixB;
                B_wr_en = 1;
                A_wr_en = 0; 
            end
            else begin 
                next = start;
               //AXIS_TREADY = 1; // Cus we are ready to start getting data at this point.  
               //count = 0; // I don't really have to worry about this cuz this would be reset to zero when the transition to a new state happens. 
            end 
        end 

        else if(present == matrixA) begin 
            AXIS_TREADY = 1;
            matrices_loaded = 0; 
            if (AXIS_TVALID && AXIS_TREADY) A_wr_en = 1;// enable the read for A in case we never go to start after the first time. Which is not gonna happen anyway.
            else A_wr_en = 0 ; 
            B_wr_en = 0; 
            // we will be writing to the address mentioned by count. 
            //if (AXIS_TREADY == 1 & AXIS_TVALID == 1)begin // because even when we are writing to A or B we want to make sure that we are actually allowed to write. 
                if (count == M*K-1 && AXIS_TREADY ==1 && AXIS_TVALID==1) begin // if all the elements have been counted for the first matrix 
                    next = matrixB; // when in state A we don't have to worry about changing AXIS T ready becuase we would still be accepting data for the seocnd matrix. 
                   // count = 0; 
                    //A_wr_en = 0; // After we are done writing to the A memroy set the write enable to zero. 
                    //B_wr_en = 1; // you'll start reading B immediately after reading A so when you finish reading A set B to 1. 
                    //count = 0; // set count back to zero when you transition states. 
                end 
                else begin 
                    next = matrixA;
                   // count = count + 1; // increment the counter every time you read to the memory. 
                end     
            //end
            // else begin 
            //     next = matrixA; 
            // end
        end 

        

        else if (present == matrixB) begin // Add dependence for B write enable on AXIS T valid and T ready. 
        AXIS_TREADY = 1;
        matrices_loaded = 0; 
            if (AXIS_TVALID && AXIS_TREADY) B_wr_en = 1; // enable the read for B in case we never go to A. 
            else B_wr_en = 0 ; 
            A_wr_en = 0;
            //if (AXIS_TREADY == 1 & AXIS_TVALID == 1)begin
                if (countB == N*K-1 && AXIS_TREADY ==1 && AXIS_TVALID==1) begin 
                    next = loaded; 
                    //count = 0; 
                    //AXIS_TREADY = 0; 
                    //B_wr_en = 0; //Really no need to do this as we already set Tready to zero. 
                    //countB = 0; // set the count for B as zero when you go to another state. 
                end 
                else begin 
                    next = matrixB; 
                    //count = count + 1; // increment the counter every time you read to the memory for matrix B. 
                end 
            //end 
            /*else begin 
                next = matrixB; 
            end */
        end 

        else if (present == loaded) begin 
            AXIS_TREADY = 0; 
            B_wr_en = 0;
            A_wr_en = 0;
            matrices_loaded = 1;
            if (compute_finished == 1) begin 
                    next = start; 
                    matrices_loaded = 0; 
                    // count = 0 ;
                    // countB = 0; 
            end 
            else begin 
                next = loaded;
            end 

        end 
    end

        

    // state register 
    always_ff @(posedge clk) begin // state only changes at the positive edge of the clk
    //K <= TUSER_K; // keep providing the value of K to the output. 
    if (reset == 1) begin 
        present <= start; 
    end
    else begin 
        present <= next; // if reset is asserted then we start at the state where we load matrix A else we the next state is assigned to the present state. 
        // if (present == next) begin 
        //     count <= count + 1; 
        // end 
        // else begin 
        //     count <= 0; 
        // end 
    end
    end 

    // count logic
    always_ff @(posedge clk) begin // if the data can be read then increment the count else do not increment the count
        if (reset == 1) begin 
            count <= 0; 
            countB <= 0; 
        end 
        
        else if(AXIS_TVALID == 1 && AXIS_TREADY == 1) begin // you make sure that the count stays the same when either are not zero. 
            if (present == next) begin 
                if(present == matrixA) begin
                    count <= count + 1; 
                end 
                else if(present == matrixB) begin
                    countB <= countB+1; 
                end
            end 
            else if (present == start && next == matrixA)begin 
                //if(present == matrixA) begin
                    count <= count + 1; 
                //end
            end
            else if (present == start && next == matrixB)begin 
                //if(present == matrixA) begin
                    countB <= countB + 1; 
                //end
            end
            else begin 
                count <= 0; 
                countB <= 0; 
            end    
        end
        if(present == loaded) begin // if in the loaded state assign the value to the count here. 
            //count <= A_read_addr; 
            //countB <= B_read_addr; 
        end 
    end 

    assign addrA = (present == loaded) ? A_read_addr: count; 
    assign addrB = (present == loaded) ? B_read_addr: countB;     
    // K logic 
    always_ff @(posedge clk) begin 
        if(present == start) begin 
            if (next == matrixA) begin 
                K <= TUSER_K; 
            end 
        end 
    end 

endmodule 

