# Base R, matching T41. Only derived CSV is read; no experimental state is touched.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args) %in% c(1,2))
root <- args[1]
status <- if(length(args)==2) toupper(args[2]) else 'PRELIMINARY'
stopifnot(status %in% c('PRELIMINARY','FINAL'))
colors <- c(A='#C46A2F', B='#7055A2', C='#167D8D')
components <- c(seconds='seconds', iterations='iterations', tool_attempts='tool attempts',
                outbox_records='outbox writes',side_effects='physical effects',
                audited_money_duplicate_keys='money audit keys',accepted_task='accepted task')
charts <- list(
  failover_time_seconds=list(title='Failover time',unit='Seconds',components='seconds'),
  task_recovery_seconds=list(title='Task recovery observation',unit='Seconds / task',components='seconds'),
  work_lost=list(title='Work lost',unit='Iterations / run',components=c('iterations','seconds')),
  duplicate_executions=list(title='Duplicate execution evidence',unit='Count / run',components=c('tool_attempts','outbox_records','side_effects','audited_money_duplicate_keys')),
  cost_per_task_usd=list(title='Cost per accepted task',unit='USD / accepted task',components='accepted_task'))
for (name in names(charts)) {
  spec <- charts[[name]]
  data <- read.csv(file.path(root,paste0(name,'.csv')),stringsAsFactors=FALSE,na.strings=c('','NA'))
  data <- data[data$component %in% spec$components,]
  data <- data[order(match(data$setup,c('A','B','C')),data$scenario,match(data$component,spec$components),data$classification,data$release),]
  panels <- if(name=='work_lost') spec$components else 'all'
  draw <- function() {
    par(mfrow=c(length(panels),1),mar=c(6.5,25,5,2),cex=.8)
    for(panel in panels) {
      d <- if(panel=='all') data else data[data$component==panel,]
      labels <- paste(d$setup,d$scenario,components[d$component])
      labels <- paste0(labels,' | ',d$classification,
                       ifelse(is.na(d$release),'',paste0(' / ',d$release)),
                       ifelse(is.na(d$conditions),'',paste0(' / ',d$conditions)),
                       ' | n=',d$n,', runs=',d$runs,', cov=',d$coverage,
                       ifelse(is.na(d$tasksPerRun),'',paste0(', N=',d$tasksPerRun)))
      margin <- par('mai')
      margin[2] <- max(margin[2], max(strwidth(labels, units='inches', cex=.68)) + .25)
      par(mai=margin)
      vals <- c(d$minimum,d$maximum); vals <- vals[is.finite(vals)]
      xmax <- if(length(vals)) max(vals) else 1
      if(xmax==0) xmax <- 1
      unit <- if(name=='work_lost') if(panel=='seconds') 'Seconds / run' else 'Iterations / run' else spec$unit
      plot(NA,xlim=c(0,xmax*1.45),ylim=c(.3,nrow(d)+.7),yaxt='n',xaxt='n',ylab='',xlab=unit,
           main=paste(spec$title,if(panel!='all') paste0(' - ',panel) else ''))
      y <- rev(seq_len(nrow(d)))
      axis(2,at=y,labels=labels,las=1,cex.axis=.68)
      if(length(vals)) {
        axis(1);abline(v=pretty(c(0,xmax)),col='#eeeeee')
      }
      for(i in seq_len(nrow(d))) {
        if(is.finite(d$median[i])) {
          segments(d$minimum[i],y[i],d$maximum[i],y[i],col=colors[d$setup[i]],lwd=2)
          points(d$median[i],y[i],col=colors[d$setup[i]],pch=if(d$classification[i] %in% c('measured','billing')) 16 else 1,cex=1.1)
        } else text(xmax*.05,y[i],if(d$classification[i]=='not_applicable') 'Not applicable' else 'Measurement unavailable',adj=0,col='#666666',cex=.75)
      }
      legend('topright',legend=c('A','B','C','Measured / billing','Other evidence (row label)'),
             col=c(colors,'#333333','#333333'),pch=c(16,16,16,16,1),bty='n',cex=.65)
      mtext(paste0(status, ': median and min-max within each row only. Missing data have no point.'),side=3,line=.5,cex=.75)
      mtext(if(name=='duplicate_executions') 'Money-key audit differs from physical effect counts; zero observed is not proof.' else
            if(name=='task_recovery_seconds') 'Failure confirmation to first runner-observed DONE; grouped upper bounds separate.' else
            if(name=='work_lost') 'A/S1 and A/S3 have four tickets; B/C have five. Unknown work lost is not zero.' else
            if(name=='cost_per_task_usd') 'Partial estimates are not billing; B uses inferred end and assumed standby.' else
            'First failed probe to first B success. No historical C/S1 probes.',side=1,line=3.8,cex=.7)
      mtext('Saved evidence snapshot only; not current live grid. Cutoff and conditions: results.json / companion CSV.',side=1,line=5,cex=.65)
    }
  }
  height <- max(900, nrow(data)*30+length(panels)*230)
  png(file.path(root,paste0(name,'.png')),width=2200,height=height,res=145);draw();dev.off()
  pdf(file.path(root,paste0(name,'.pdf')),width=15,height=height/145,timestamp=FALSE);draw();dev.off()
}
