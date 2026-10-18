module mac_pipe #(
parameter INW = 12,
parameter OUTW = 32,
localparam MINVAL = (64'd1<<(OUTW-1)),
localparam MAXVAL = (64'd1<<(OUTW-1))-1
)(
input signed [INW-1:0] in0, in1,
output logic signed [OUTW-1:0] out,
input clk, reset, clear_acc, valid_input
);

logic signed [2*INW -1 : 0] mult; //output signal for the multiplication. 
logic signed [2*INW -1 : 0] mult_out; //output signal for the multiplication. 
logic signed [OUTW-1 :0] sum; //output signal for the adder. 
logic valid; 
//logic signed [OUTW-1 :0] feedback ; // this is the signal that reps the value that is fed back from the register to the adder. 

always_comb begin 
    mult = in0* in1; 
    sum = mult_out + out; 
    if (out[OUTW-1] == mult_out[2*INW-1] && out[OUTW-1] != sum[OUTW-1]) begin // checks for overflow and underflow. 
            if(out[OUTW-1] == 0) begin 
                sum = MAXVAL; 
            end
            else if (out[OUTW-1] == 1) begin 
                sum = MINVAL; 
            end
    end
end 

always_ff @(posedge clk) begin
    if (reset == 1) begin
        out <= 0; // register resets to 0 when reset is synchronously asserted. 
        //feedback<=  0;
    end
    else begin
        mult_out <= mult; 
        valid <= valid_input; 
        if(clear_acc == 1) begin 
            out <= 0;
            //feedback <= 0;
        end 
        else if(valid==1) begin
            out <= sum; 
            //feedback <= sum;
        end  
    end           
end


endmodule