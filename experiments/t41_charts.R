# Initial two-run evidence plots only; no aggregate T53 reporting.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args) == 1)
root <- args[1]
d <- read.csv(file.path(root, 'per-task.csv'), stringsAsFactors=FALSE)
stopifnot(nrow(d)==10, all(is.finite(d$doneLowerSeconds)), all(d$doneUpperSeconds >= d$doneLowerSeconds))
colors <- ifelse(d$run=='c-s1-r4', '#167D8D', '#7055A2')
plot_recovery <- function() {
  par(mar=c(5, 10, 5, 2))
  plot(NA, xlim=range(c(d$doneLowerSeconds,d$observedRecoveryUpperSeconds))+c(-4,4), ylim=c(.5,10.5),
       yaxt='n', ylab='', xlab='Seconds after failure confirmation',
       main='Recovery evidence: DONE bounds and grouped observations')
  axis(2, at=1:10, labels=paste(d$run, sub('.*-v1-', 'v1-', d$task)), las=1, cex.axis=.8)
  segments(d$doneLowerSeconds,1:10,d$doneUpperSeconds,1:10,col=colors,lwd=3)
  points(d$doneUpperSeconds,1:10,pch=16,col=colors)
  points(d$observedRecoveryUpperSeconds,1:10,pch=2,col=colors)
  legend('bottomright', c('Final-iteration/lease-release conditional interval','Operator grouped DONE upper bound'),
         pch=c(16,2), bty='n',cex=.75)
  mtext('No original task_done timestamps. Cross-host clock skew unmeasured; these are not exact recovery points.', side=3,line=.3,cex=.7)
  grid(nx=NULL,ny=NA,col='#dddddd')
}
plot_coverage <- function() {
  par(mfrow=c(1,2),mar=c(5,4,4,1))
  barplot(c(100,100),names.arg=c('Run 4','Run 5'),ylim=c(0,115),col=c('#167D8D','#7055A2'),
          ylab='Percent of accepted tasks',main='Snapshot completion and correctness')
  text(c(.7,1.9),c(105,105),labels=c('5/5 DONE, 5/5 correct','5/5 DONE, 5/5 correct'),cex=.7)
  plot.new();title('Evidence gaps retained as unknown')
  text(.03,.85,'Probe-based failover: unavailable',adj=0)
  text(.03,.69,'Total work lost: unavailable',adj=0)
  text(.03,.53,'Physical duplicates: unavailable',adj=0)
  text(.03,.37,'Model divergence: unavailable',adj=0)
  text(.03,.21,'Full cost/task: unavailable',adj=0)
  mtext('No zero bars are substituted for missing evidence.',side=1,line=1,cex=.7)
}
for (name in c('recovery-evidence','completion-and-coverage')) {
  draw <- if(name=='recovery-evidence') plot_recovery else plot_coverage
  png(file.path(root,paste0(name,'.png')),width=1400,height=850,res=130)
  draw();dev.off()
  pdf(file.path(root,paste0(name,'.pdf')),width=11,height=6.5)
  draw();dev.off()
}
